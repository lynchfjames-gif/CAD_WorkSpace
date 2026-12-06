"""Project configuration for controlled CAD export."""

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
import math
import re
import stat
from tempfile import gettempdir

from cad_validate import load_requirements
from .utils import digest, json_bytes, parse_json, relative_path, token


STEP_REQUIRED = (
    {"step_import"}, {"valid_geometry"}, {"solid_count"}, {"bbox_x"}, {"bbox_y"}, {"bbox_z"},
    {"volume"}, {"through_hole_count"}, {"hole_axes"}, {"hole_centers", "hole_centers_xy"},
    {"hole_diameters", "hole_diameter"}, {"hole_spacing"},
)


@dataclass(frozen=True)
class Project:
    root: Path
    path: Path
    config_hash: str
    project_id: str
    revision: str
    source: Path
    factory: str
    requirements: Path
    requirements_hash: str
    required_checks: frozenset[str]

    @property
    def draft(self) -> Path:
        return relative_path(self.root, "exports/draft")

    @property
    def released(self) -> Path:
        reject_managed_v1(self.root, {"project_id": self.project_id, "revision": self.revision})
        return relative_path(self.root, "exports/released")


def load_project(path: Path) -> Project:
    """Read the project and identify the full mandatory STEP check set."""
    if path.is_symlink() or path.is_junction():
        raise ValueError("linked project configuration")
    path = path.resolve(strict=True)
    data = path.read_bytes()
    config = parse_json(data)
    if config.get("schema_version") != "1.0":
        raise ValueError("unsupported project schema version")
    reject_managed_v1(path.parent, config)
    project_id, revision = token(config.get("project_id")), token(config.get("revision"))
    if str(config.get("status", "")).strip().upper() == "CONCEPT":
        raise ValueError("controlled export requires a project beyond concept status")
    intent = config.get("deliverable_intent", {})
    supported_keys = {"drawings", "bom", "tolerance_analysis"}
    if (not isinstance(intent, dict) or intent.keys() - supported_keys
            or any(type(value) is not bool for value in intent.values())):
        raise ValueError("invalid deliverable_intent")
    for name, requested in intent.items():
        if requested:
            raise ValueError(f"controlled export cannot supply the required {name} evidence")
    if config.get("units") != {"length": "mm", "angle": "deg", "mass": "kg", "force": "N"}:
        raise ValueError("expected project units mm, deg, kg and N")
    for name in ("drawings", "bom", "tolerance_analysis"):
        if name in config and (not isinstance(config[name], dict) or config[name].get("enabled") is not False):
            raise ValueError(f"Milestone A cannot supply the required {name} evidence")
    geometry = config.get("geometry")
    validation = config.get("validation")
    exports = config.get("exports")
    if not all(isinstance(group, dict) for group in (geometry, validation, exports)):
        raise ValueError("project needs geometry, validation and exports objects")
    factory = geometry.get("factory")
    if geometry.get("engine") != "cadquery" or not isinstance(factory, str) or not factory.isidentifier():
        raise ValueError("expected a named CadQuery factory")
    if validation.get("required_for_release") is not True:
        raise ValueError("STEP validation is required for release")
    if (exports.get("formats") != ["STEP", "STL"] or exports.get("draft_directory") != "exports/draft"
            or exports.get("release_directory") != "exports/released"):
        raise ValueError("expected STEP/STL and the standard draft and release directories")
    if config.get("release") != {"human_approval_required": True, "checksum_required": True,
                                 "overwrite_existing_revision": False}:
        raise ValueError("expected mandatory human approval, checksums and immutable revisions")
    source = relative_path(path.parent, geometry.get("source"))
    requirements = relative_path(path.parent, validation.get("requirements"))
    if source.suffix.lower() != ".py" or requirements.suffix.lower() != ".json":
        raise ValueError("expected Python source and JSON requirements")
    limits, requirements_hash = load_requirements(requirements)
    if (limits["project_id"], limits["revision"]) != (project_id, revision):
        raise ValueError("requirements identity differs from project")
    required = {"step_import"} | {name for name, check in limits["inspections"].items()
                                  if check.get("required", True)}
    if any(not options & required for options in STEP_REQUIRED):
        raise ValueError("requirements omit a mandatory STEP inspection")
    return Project(path.parent, path, digest(data), project_id, revision, source, factory, requirements,
                   requirements_hash, frozenset(required))



# Installed policy. Project input, environment variables and CLI options cannot
# redirect the authority. Administrators provision this location out of band.
AUTHORITY_ROOT = Path("C:/ProgramData/CAD_WorkSpace/ReleaseAuthority")
WORKSPACE = Path(__file__).resolve().parents[2]
V2_SCOPE = "manufacturing_engineering_package"
FORMATS = {"drawing": {"PDF", "SVG", "DXF"}, "bom": {"CSV", "JSON", "MD"},
           "tolerance": {"JSON", "MD"}}
V2_FIELDS = {"deliverable_obligations", "geometry_requirements", "distribution", "release_scope"}


def safe_path(path: Path) -> Path:
    """Reject link/reparse ancestors before resolving a local path."""
    path = Path(path).absolute()
    current = Path(path.anchor)
    for part in path.parts[1:]:
        if (part in (".", "..") or part.endswith((".", " "))
                or PureWindowsPath(part).is_reserved()
                or re.search(r'[:<>"|?*\x00-\x1f]', part)):
            raise ValueError(f"unsafe path component: {part}")
        current /= part
        try:
            status = current.lstat()
        except FileNotFoundError:
            continue
        if (current.is_symlink() or current.is_junction()
                or getattr(status, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError(f"unsupported linked or reparse path: {current}")
    return current


def safe_relative(root: Path, path: str) -> Path:
    return safe_path(relative_path(safe_path(root), path))


def v2_json(data: bytes) -> dict:
    value = parse_json(data)

    def finite(item):
        if isinstance(item, dict):
            return all(map(finite, item.values()))
        if isinstance(item, list):
            return all(map(finite, item))
        return not isinstance(item, float) or math.isfinite(item)

    if not finite(value):
        raise ValueError("nonfinite controlled JSON")
    return value


def utc_value(value):
    if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)", value):
        raise ValueError("expected explicit UTC timestamp")
    return datetime.fromisoformat(value)


def validate_v2(schema_file, value, definition=None):
    """Validate the bounded JSON Schema vocabulary used by the four v2 schemas."""
    schema = v2_json((WORKSPACE / "05_Tools" / "schemas" / schema_file).read_bytes())

    def validate(rule, item, field):
        def reject():
            raise ValueError(f"invalid v2 contract at {field}")

        if "$ref" in rule:
            validate(schema["$defs"][rule["$ref"].split("/")[-1]], item, field)
            return
        if "oneOf" in rule:
            matches = 0
            for option in rule["oneOf"]:
                try:
                    validate(option, item, field)
                except ValueError:
                    continue
                matches += 1
            if matches != 1:
                reject()
            return
        types = {"object": dict, "array": list, "string": str,
                 "boolean": bool, "integer": int}
        if "type" in rule and type(item) is not types[rule["type"]]:
            reject()
        if "const" in rule and (type(item) is not type(rule["const"]) or item != rule["const"]):
            reject()
        if "enum" in rule and item not in rule["enum"]:
            reject()
        if "minimum" in rule and item < rule["minimum"]:
            reject()
        if isinstance(item, str):
            if "pattern" in rule and not re.fullmatch(rule["pattern"], item):
                reject()
            if len(item) < rule.get("minLength", 0) or ("minLength" in rule and not item.strip()):
                reject()
            if rule.get("format") == "date-time":
                utc_value(item)
        if isinstance(item, dict):
            if not set(rule.get("required", ())) <= item.keys():
                reject()
            props = rule.get("properties", {})
            additional = rule.get("additionalProperties", True)
            for key, child in item.items():
                child_rule = props.get(key, additional)
                if child_rule is False:
                    reject()
                if isinstance(child_rule, dict):
                    validate(child_rule, child, f"{field}.{key}")
        if isinstance(item, list):
            if len(item) < rule.get("minItems", 0):
                reject()
            if rule.get("uniqueItems") and len({json_bytes(child) for child in item}) != len(item):
                reject()
            if "items" in rule:
                for index, child in enumerate(item):
                    validate(rule["items"], child, f"{field}[{index}]")

    validate(schema if definition is None else schema["$defs"][definition], value, definition or "$")


def exact_bytes(root: Path, record: dict) -> bytes:
    raw = safe_relative(root, record["path"]).read_bytes()
    if len(raw) != record["bytes"] or digest(raw) != record["sha256"]:
        raise ValueError(f"stale or altered approved bytes: {record['path']}")
    return raw


def record_for(base, path, **fields):
    raw = safe_relative(base, path).read_bytes()
    return {"path": path, "sha256": digest(raw), "bytes": len(raw), **fields}


def registry_records(authority):
    folder = safe_relative(authority, "registrations")
    if not folder.exists():
        return
    seen = set()
    for file in sorted(folder.iterdir()):
        if file.suffix.lower() != ".json":
            raise ValueError("unexpected file in trusted registration directory")
        raw = safe_path(file).read_bytes()
        registration = v2_json(raw)
        validate_v2("project_v2.schema.json", registration, "registration")
        project_root = Path(registration["project_root"])
        if not project_root.is_absolute() or safe_path(project_root) != project_root:
            raise ValueError("invalid registered project root")
        identity = (registration["project_id"].casefold(), registration["revision"].casefold())
        if identity in seen or utc_value(registration["registered_at_utc"]) > datetime.now(timezone.utc):
            raise ValueError("conflicting or future registration")
        seen.add(identity)
        yield file, registration, raw


def reject_managed_v1(root, data):
    if V2_FIELDS & data.keys():
        raise ValueError("v2 fields cannot use the v1 exporter")
    for _, registration, _ in registry_records(AUTHORITY_ROOT):
        registered_root = Path(registration["project_root"])
        same_identity = (str(data.get("project_id", "")).casefold(), str(data.get("revision", "")).casefold()) == (
            registration["project_id"].casefold(), registration["revision"].casefold())
        if root.is_relative_to(registered_root) or same_identity:
            raise ValueError("registered v2 project cannot use the v1 exporter")


@dataclass(frozen=True)
class ProjectV2:
    path: Path
    config: dict
    registration: dict
    registration_path: Path
    registration_hash: str
    authority: Path
    required_checks: frozenset[str]
    simulated: bool

    @property
    def root(self):
        return self.path.parent

    @property
    def project_id(self):
        return self.config["project_id"]

    @property
    def revision(self):
        return self.config["revision"]

    @property
    def config_hash(self):
        return self.registration["configuration"]["sha256"]

    @property
    def requirements_hash(self):
        return self.config["geometry_requirements"]["sha256"]

    @property
    def draft(self):
        return safe_relative(self.root, "exports/draft")

    @property
    def released(self):
        return safe_relative(self.root, "exports/released")

    def live_input(self, record):
        return safe_relative(self.root if record["root"] == "project" else WORKSPACE, record["path"])


def _approved_inputs(project):
    """Require the exact declared source and engineering input closure."""
    config = project.config
    found = {}
    for item in project.registration["approved_inputs"]:
        key = item["root"], item["path"].casefold()
        if key in found:
            raise ValueError("duplicate or case-colliding approved input")
        if item["root"] == "workspace" and not (
                item["path"] == "requirements-lock.txt" and item["role"] == "dependency_lock"
                or item["path"].startswith("04_Component_Library/") and item["role"] == "component_reference"):
            raise ValueError("unapproved workspace input")
        root = project.root if item["root"] == "project" else WORKSPACE
        exact_bytes(root, item)
        found[key] = item
    expected = {}

    def require(path, role, root="project", bound=None):
        key = root, path.casefold()
        item = found.get(key)
        if (not item or item["path"] != path or item["role"] != role
                or (bound and any(item[k] != bound[k] for k in ("sha256", "bytes") if k in bound))):
            raise ValueError(f"missing or differently registered {role}: {path}")
        expected[key] = item

    geometry = config["geometry"]
    require(geometry["source"], "factory")
    if not geometry["source"].endswith(".py") or not geometry["factory"].isidentifier():
        raise ValueError("expected a named Python geometry factory")
    for dependency in geometry["source_dependencies"]:
        require(dependency["path"], dependency["role"])
        if dependency["role"] == "module" and not dependency["path"].endswith(".py"):
            raise ValueError("local source modules must be Python files")
    require("requirements-lock.txt", "dependency_lock", "workspace")
    geometry_req = config["geometry_requirements"]
    require(geometry_req["path"], "geometry_requirements", bound=geometry_req)

    disciplines = set()
    obligation_ids = set()
    for oid, obligation in config["deliverable_obligations"].items():
        token(oid)
        if oid.casefold() in obligation_ids:
            raise ValueError("ambiguous obligation identity")
        obligation_ids.add(oid.casefold())
        kind = obligation["type"]
        disciplines.add(kind)
        if obligation["applicability"] == "EXCLUDED":
            reference = obligation["exclusion"]
            require(reference["path"], "exclusion", bound=reference)
            exclusion = v2_json(exact_bytes(project.root, reference))
            validate_v2("project_v2.schema.json", exclusion, "exclusion")
            if ((exclusion["project_id"], exclusion["revision"], exclusion["obligation_id"])
                    != (project.project_id, project.revision, oid)
                    or exclusion["reviewer"] not in project.registration["reviewers"]
                    or utc_value(exclusion["decided_at_utc"]) > utc_value(project.registration["registered_at_utc"])):
                raise ValueError("unauthorized or stale scope exclusion")
            continue
        specification = obligation["specification"]
        require(specification["path"], "specification", bound=specification)
        spec_path = safe_relative(project.root, specification["path"])
        data = v2_json(spec_path.read_bytes())
        if (data.get("project_id"), data.get("revision")) != (project.project_id, project.revision):
            raise ValueError("foreign project or revision specification")
        formats = set(obligation["formats"])
        if (not formats <= FORMATS[kind] or (kind != "drawing" and formats != FORMATS[kind])
                or (kind == "drawing" and formats != set(data.get("formats", [])))):
            raise ValueError("required output formats differ from approved discipline specification")
        if kind == "bom":
            from bom_generator import _read_manifest
            manifest = _read_manifest(spec_path)
            for key, path in manifest.sources.items():
                ref = manifest.parts[key]["source"]
                base = WORKSPACE if ref["scope"] == "workspace" else project.root
                require(path.relative_to(base).as_posix(), "component_reference", ref["scope"], ref)
        elif kind == "tolerance":
            from tolerance_analysis import load_stack, source_path
            stack = load_stack(spec_path)[2]
            for _, _, _, ref in stack.variables.values():
                if ref is not None:
                    path = source_path(ref["path"], spec_path.parent)
                    require(path.relative_to(project.root).as_posix(), "dimensional_reference", bound=ref)
        else:
            from drawing_generator import validate_specification
            validate_specification(data)
    if disciplines != set(FORMATS):
        raise ValueError("each engineering discipline needs a registered obligation or exclusion")
    if expected != found:
        raise ValueError("approved input inventory contains unnecessary or undeclared records")
    for item in config["distribution"]:
        oid = item.get("obligation_id")
        if item["role"] in {"STEP", "STL"}:
            if oid is not None:
                raise ValueError("geometry distribution cannot name a discipline")
            continue
        obligation = config["deliverable_obligations"].get(oid)
        if (not obligation or obligation["type"] != "drawing" or obligation["applicability"] != "REQUIRED"
                or item["role"] not in obligation["formats"]):
            raise ValueError("unapproved external drawing role")


def load_project_v2(path: Path, *, _test_authority: Path | None = None) -> ProjectV2:
    """Load only an externally registered project from the fixed authority."""
    path = safe_path(path)
    authority = safe_path(_test_authority if _test_authority is not None else AUTHORITY_ROOT)
    if _test_authority is not None:
        temp = safe_path(Path(gettempdir()))
        if (not path.is_relative_to(temp) or not authority.is_relative_to(temp)
                or authority == temp or path.parent == temp
                or authority.is_relative_to(path.parent) or path.parent.is_relative_to(authority)):
            raise ValueError("simulation requires separate isolated temporary roots")
    raw = path.read_bytes()
    data = v2_json(raw)
    validate_v2("project_v2.schema.json", data)
    token(data["project_id"])
    token(data["revision"])
    if data["status"] not in {"DESIGN_IN_PROGRESS", "PENDING_VALIDATION", "VALIDATED"}:
        raise ValueError("project lifecycle does not permit a v2 draft")
    registrations = [(f, r, b) for f, r, b in registry_records(authority)
                     if Path(r["project_root"]) == path.parent
                     and (r["project_id"], r["revision"]) == (data["project_id"], data["revision"])]
    if len(registrations) != 1:
        raise ValueError("missing or conflicting independently managed v2 registration")
    file, registration, registration_bytes = registrations[0]
    if (registration["configuration"]["path"] != path.name
            or exact_bytes(path.parent, registration["configuration"]) != raw
            or (registration["release_scope"], registration["obligations"], registration["distribution"])
            != (data["release_scope"], data["deliverable_obligations"], data["distribution"])):
        raise ValueError("configuration or scope differs from trusted registration")
    approval_dir = safe_relative(authority, registration["approval_directory"])
    if not approval_dir.is_relative_to(authority / "approvals") or not approval_dir.is_dir():
        raise ValueError("missing trusted approval location")
    req = safe_relative(path.parent, data["geometry_requirements"]["path"])
    limits, requirement_hash = load_requirements(req)
    if ((limits["project_id"], limits["revision"]) != (data["project_id"], data["revision"])
            or requirement_hash != data["geometry_requirements"]["sha256"]):
        raise ValueError("geometry requirements identity or hash differs")
    required = {"step_import"} | {name for name, check in limits["inspections"].items() if check.get("required", True)}
    if any(not names & required for names in STEP_REQUIRED):
        raise ValueError("requirements omit a mandatory STEP inspection")
    project = ProjectV2(path, data, registration, file, digest(registration_bytes), authority,
                        frozenset(required), _test_authority is not None)
    _approved_inputs(project)
    return project
