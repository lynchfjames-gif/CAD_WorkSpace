"""Project configuration for controlled CAD export."""

from dataclasses import dataclass
from pathlib import Path

from cad_validate import load_requirements
from .utils import digest, parse_json, relative_path, token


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
