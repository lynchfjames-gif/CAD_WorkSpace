"""Generate and independently verify draft bills of materials using only Python."""

import argparse
from collections import Counter, defaultdict, deque
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from fractions import Fraction
from hashlib import sha256
from html import escape, unescape
from io import StringIO
import json
from pathlib import Path, PureWindowsPath
import re
import sys
from uuid import uuid4


WORKSPACE = Path(__file__).resolve().parents[1]
STATUS = "DRAFT — NOT RELEASED"
OUTPUTS = ("bom.csv", "bom.json", "bom.md")
DETAILS = ("material", "finish", "manufacturer", "manufacturer_part_number",
           "supplier", "supplier_part_number")
PART_ID = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}"
DECIMAL = r"(?:0|[1-9][0-9]*)(?:\.[0-9]+)?"
REPORT_VERSION = "1.0"


def _digest(data):
    return sha256(data).hexdigest()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _nonfinite(value):
    raise ValueError(f"nonfinite JSON value: {value}")


def _json(data):
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique, parse_constant=_nonfinite)


def _json_bytes(data):
    return (json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()


def _fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() <= set(required) | set(optional):
        raise ValueError("missing or unexpected manifest fields")


def _token(value):
    if (not isinstance(value, str) or not re.fullmatch(PART_ID, value)
            or value.endswith(".") or PureWindowsPath(value).is_reserved()):
        raise ValueError(f"invalid identity token: {value!r}")
    return value


def _text(value):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError("expected nonempty printable single-line text")


def _key(value):
    _fields(value, ("part_number", "revision"))
    return _token(value["part_number"]), _token(value["revision"])


def _identity(key):
    return dict(zip(("part_number", "revision"), key))


def _case(key):
    return tuple(v.casefold() for v in key)


def _path(raw):
    """Validate native paths without collapsing traversal or following links."""
    path = Path(raw).absolute()
    current = Path(path.anchor)
    for segment in path.parts[1:]:
        if (segment in (".", "..") or segment.endswith((".", " "))
                or re.search(r'[<>:"|?*\x00-\x1f]', segment)
                or PureWindowsPath(segment).is_reserved()):
            raise ValueError(f"unsafe path component: {segment!r}")
        current /= segment
        if current.is_symlink() or current.is_junction():
            raise ValueError(f"linked path is unsupported: {current}")
    return current


def _reference_path(project, reference):
    raw = reference["path"]
    if (not isinstance(raw, str) or any(part in ("", ".", "..") for part in raw.split("/"))
            or any(mark in raw for mark in ("\\", ":"))):
        raise ValueError("expected a safe relative source path")
    base = project if reference["scope"] == "project" else WORKSPACE
    candidate = _path(base.joinpath(*raw.split("/")))
    approved = base if reference["scope"] == "project" else WORKSPACE / "04_Component_Library"
    if not candidate.is_relative_to(approved) or candidate == approved:
        raise ValueError("source path is outside its approved root")
    return candidate


@dataclass(frozen=True)
class Manifest:
    path: Path
    sha256: str
    data: dict
    root: tuple
    parts: dict
    children: dict
    order: list
    sources: dict


def _parse_source(project, part, key):
    ref = part["source"]
    _fields(ref, ("scope", "path", "sha256", "identity"))
    if ref["scope"] not in ("project", "workspace"):
        raise ValueError("invalid source scope")
    if _key(ref["identity"]) != key:
        raise ValueError("source identity or revision differs from component")
    if not isinstance(ref["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", ref["sha256"]):
        raise ValueError("invalid source SHA-256")
    return _reference_path(project, ref)


def _read_manifest(path):
    path = _path(path)
    if path.suffix.lower() != ".json":
        raise ValueError("assembly manifest must be a JSON file")
    raw = path.read_bytes()
    data = _json(raw)
    _fields(data, ("schema_version", "project_id", "revision", "root", "components", "occurrences"),
            ("currency", "cost_basis"))
    if data["schema_version"] != "1.0":
        raise ValueError("unsupported assembly manifest schema version")
    _token(data["project_id"])
    _token(data["revision"])
    root = _key(data["root"])
    currency = data.get("currency")
    if "currency" in data and (not isinstance(currency, str) or not re.fullmatch("[A-Z]{3}", currency)):
        raise ValueError("currency must be one declared uppercase three-letter code")
    if "cost_basis" in data and data["cost_basis"] not in ("synthetic", "provided"):
        raise ValueError("cost_basis must be synthetic or provided")
    if not isinstance(data["components"], list) or not data["components"]:
        raise ValueError("expected explicit component definitions")
    if not isinstance(data["occurrences"], list):
        raise ValueError("occurrences must be a list")
    parts, sources, identities = {}, {}, set()
    for part in data["components"]:
        _fields(part, ("part_number", "revision", "description", "classification"),
                (*DETAILS, "unit_cost", "unit_mass_kg", "source", "required_fields"))
        key = _key({k: part[k] for k in ("part_number", "revision")})
        if _case(key) in identities:
            raise ValueError("duplicate or conflicting component definition")
        identities.add(_case(key))
        parts[key] = part
        if part["classification"] not in ("ASSEMBLY", "MAKE", "BUY"):
            raise ValueError("invalid classification")
        for field in ("description", *DETAILS):
            if field in part:
                _text(part[field])
        for field in ("unit_cost", "unit_mass_kg"):
            if field in part and (not isinstance(part[field], str) or not re.fullmatch(DECIMAL, part[field])):
                raise ValueError(f"{field} requires an exact nonnegative decimal string")
        if "unit_cost" in part and currency is None:
            raise ValueError("explicit unit costs require one declared currency")
        required = part.get("required_fields", [])
        if (not isinstance(required, list)
                or any(field not in (*DETAILS, "unit_cost", "unit_mass_kg", "source") for field in required)
                or len(required) != len(set(required))):
            raise ValueError("invalid or duplicate required information fields")
        if "source" in part:
            sources[key] = _parse_source(path.parent, part, key)
    if root not in parts:
        raise ValueError("root component is undefined")

    children = defaultdict(list)
    indegree = dict.fromkeys(parts, 0)
    occurrence_ids = set()
    for edge in data["occurrences"]:
        _fields(edge, ("id", "parent", "child", "quantity", "units"))
        identifier = _token(edge["id"]).casefold()
        if identifier in occurrence_ids:
            raise ValueError("duplicate or conflicting occurrence identifier")
        occurrence_ids.add(identifier)
        parent, child = _key(edge["parent"]), _key(edge["child"])
        if parent not in parts or child not in parts:
            raise ValueError("unknown parent or child component")
        if parts[parent]["classification"] != "ASSEMBLY":
            raise ValueError("only an ASSEMBLY can have children")
        if edge["units"] != "EA" or type(edge["quantity"]) is not int or edge["quantity"] <= 0:
            raise ValueError("quantity must be a positive integral EA count")
        children[parent].append((child, edge["quantity"]))
        indegree[child] += 1
    if any(not children[key] for key, part in parts.items() if part["classification"] == "ASSEMBLY"):
        raise ValueError("ASSEMBLY requires at least one child occurrence")
    ready = deque(sorted(k for k, degree in indegree.items() if degree == 0))
    roots = list(ready)
    order = []
    while ready:
        parent = ready.popleft()
        order.append(parent)
        for child, _ in children[parent]:
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    if len(order) != len(parts):
        raise ValueError("circular assembly relationship")
    if roots != [root]:
        raise ValueError("invalid or ambiguous root, including disconnected components")
    return Manifest(path, _digest(raw), data, root, parts, children, order, sources)


def _rollup(manifest):
    quantities = Counter({manifest.root: 1})
    for parent in manifest.order:
        for child, count in manifest.children[parent]:
            quantities[child] += quantities[parent]*count
    return quantities


def _decimal_string(value):
    if value is None:
        return None
    return format(value, "f")


def _production_amounts(manifest, quantities, leaves):
    """Independent Decimal fields are generated with sufficient precision and no rounding."""
    amounts = {}
    for field in ("unit_cost", "unit_mass_kg"):
        texts = [manifest.parts[key][field].split(".", 1) for key in leaves if field in manifest.parts[key]]
        integral_digits = max((len(parts[0]) for parts in texts), default=1)
        fractional_digits = max((len(parts[-1]) for parts in texts if len(parts) == 2), default=0)
        with localcontext() as ctx:
            ctx.prec = (max(q.bit_length() for q in quantities.values())//3
                        + len(leaves).bit_length() + integral_digits + fractional_digits + 4)
            rows = {key: quantities[key]*Decimal(manifest.parts[key][field])
                    for key in leaves if field in manifest.parts[key]}
            amounts[field] = rows, sum(rows.values(), Decimal("0"))
    return amounts


def _independent_quantities(manifest):
    """Derive instance counts by summing products over distinct parent paths."""
    parents = defaultdict(list)
    for edge in manifest.data["occurrences"]:
        parents[_key(edge["child"])].append((_key(edge["parent"]), edge["quantity"]))
    values = {manifest.root: 1}
    remaining = set(manifest.parts) - {manifest.root}
    while remaining:
        verified = [key for key in remaining if all(parent in values for parent, _ in parents[key])]
        if not verified:
            raise ValueError("unresolved occurrence graph")
        for key in verified:
            values[key] = sum(values[parent]*count for parent, count in parents[key])
        remaining.difference_update(verified)
    return values


def _exact_fraction(value):
    """Format an exact terminating Fraction without relying on Decimal arithmetic."""
    denominator = value.denominator
    places = 0
    while 10**places % denominator:
        places += 1
    numerator = value.numerator*(10**places//denominator)
    text = str(numerator).zfill(places+1)
    return text if not places else text[:-places] + "." + text[-places:]


def _independent_amounts(manifest, quantities, leaves):
    amounts = {}
    for field in ("unit_cost", "unit_mass_kg"):
        entries = {key: Fraction(manifest.parts[key][field])*quantities[key]
                   for key in leaves if field in manifest.parts[key]}
        amounts[field] = ({key:_exact_fraction(value) for key,value in entries.items()},
                          _exact_fraction(sum(entries.values(), Fraction())))
    return amounts


def _parts_of(manifest):
    physical, assemblies = [], []
    for key in sorted(manifest.parts, key=lambda k: (_case(k), k)):
        (assemblies if manifest.parts[key]["classification"] == "ASSEMBLY" else physical).append(key)
    return physical, assemblies


def _build_bom(manifest):
    quantities = _rollup(manifest)
    leaves, assemblies = _parts_of(manifest)
    amounts = _production_amounts(manifest, quantities, leaves)
    costs, masses = (amounts[field][0] for field in ("unit_cost", "unit_mass_kg"))
    items = [{"item": index, **_identity(key), "quantity": quantities[key], "units": "EA",
              "classification": manifest.parts[key]["classification"],
              "extended_cost": _decimal_string(costs.get(key)),
              "extended_mass_kg": _decimal_string(masses.get(key))}
             for index, key in enumerate(leaves, 1)]
    totals = {}
    for field, label in (("unit_cost", "cost"), ("unit_mass_kg", "mass_kg")):
        rows, subtotal = amounts[field]
        complete = len(rows) == len(leaves)
        totals[label] = {"known_subtotal": _decimal_string(subtotal), "complete": complete,
                         "total": _decimal_string(subtotal) if complete else None}
    return {"schema_version": REPORT_VERSION, "project_id":manifest.data["project_id"],
            "revision":manifest.data["revision"], "document_status":STATUS,
            "manifest_sha256":manifest.sha256, "assembly_manifest":manifest.data,
            "items":items, "assembly_instances": [{**_identity(key),"quantity":quantities[key],"units":"EA"}
                                                    for key in assemblies], "totals":totals}


# The CSV uses one stable header and typed records. Markdown presents the same
# cells in four narrower tables. The structured JSON retains the exact source values.
COLUMNS = {
    "SUMMARY": ("project_id", "revision", "root_part", "root_revision", "status", "manifest_sha256",
                "currency", "cost_basis", "known_cost_subtotal", "cost_complete", "cost_total",
                "known_mass_subtotal_kg", "mass_complete", "mass_total_kg"),
    "ITEM": ("item", "part_number", "part_revision", "classification", "quantity", "units",
             "description", *DETAILS, "unit_cost", "extended_cost", "unit_mass_kg", "extended_mass_kg"),
    "ASSEMBLY": ("part_number", "part_revision", "classification", "quantity", "units", "description"),
    "OCCURRENCE": ("occurrence", "parent", "parent_revision", "child", "child_revision", "quantity", "units"),
}
CSV_HEADER = ("record", *dict.fromkeys(field for names in COLUMNS.values() for field in names))


def _cell(value):
    if value is None:
        return ""
    if type(value) is bool:
        return str(value).lower()
    return str(value)


def _tables(manifest, bom):
    project = manifest.data
    cost, mass = bom["totals"]["cost"], bom["totals"]["mass_kg"]
    tables = {"SUMMARY": [(
        project["project_id"], project["revision"], *manifest.root, STATUS, manifest.sha256,
        project.get("currency"), project.get("cost_basis"), cost["known_subtotal"], cost["complete"],
        cost["total"], mass["known_subtotal"], mass["complete"], mass["total"]
    )]}
    items = []
    for item in bom["items"]:
        key = item["part_number"], item["revision"]
        part = manifest.parts[key]
        items.append((item["item"], *key, item["classification"], item["quantity"], item["units"],
                      part["description"], *(part.get(f) for f in DETAILS), part.get("unit_cost"),
                      item["extended_cost"], part.get("unit_mass_kg"), item["extended_mass_kg"]))
    tables["ITEM"] = items
    tables["ASSEMBLY"] = [(a["part_number"], a["revision"], "ASSEMBLY", a["quantity"], a["units"],
                           manifest.parts[a["part_number"], a["revision"]]["description"])
                          for a in bom["assembly_instances"]]
    tables["OCCURRENCE"] = [(e["id"], *_key(e["parent"]), *_key(e["child"]), e["quantity"], e["units"])
                            for e in sorted(project["occurrences"], key=lambda e:e["id"].casefold())]
    return {section: [tuple(map(_cell, row)) for row in rows] for section, rows in tables.items()}


def _spreadsheet_text(value):
    if value.lstrip().startswith(("=", "+", "-", "@", "'", "＝", "＋", "－", "＠")):
        return "'" + value
    return value


def _csv_rows(tables):
    for section, rows in tables.items():
        for row in rows:
            yield {"record":section, **{key:_spreadsheet_text(value)
                                        for key,value in zip(COLUMNS[section],row,strict=True)}}


def _markdown_cell(value):
    # Numeric character references prevent Markdown, HTML, links, or pipe
    # syntax in free-text fields from changing the emitted table structure.
    value = escape(value, quote=False)
    return re.sub(r"[|\\`*_\[\]~!]", lambda m:f"&#{ord(m[0])};", value)


def _markdown(tables):
    lines = ["# Bill of materials", "", STATUS, ""]
    for section, rows in tables.items():
        lines.extend([f"## {section}", "", "| " + " | ".join(COLUMNS[section]) + " |",
                      "| " + " | ".join("---" for _ in COLUMNS[section]) + " |"])
        lines.extend("| " + " | ".join(map(_markdown_cell,row)) + " |" for row in rows)
        lines.append("")
    return "\n".join(lines)


def _read_markdown(text):
    lines = text.splitlines()
    if lines[:4] != ["# Bill of materials", "", STATUS, ""]:
        raise ValueError("invalid Markdown BOM title or draft status")
    offset = 4
    tables = {}
    for section, cols in COLUMNS.items():
        expected = [f"## {section}", "", "| " + " | ".join(cols) + " |",
                    "| " + " | ".join("---" for _ in cols) + " |"]
        if lines[offset:offset+4] != expected:
            raise ValueError("invalid Markdown BOM section or columns")
        offset += 4
        rows = []
        while offset < len(lines) and lines[offset]:
            line = lines[offset]
            if not line.startswith("| ") or not line.endswith(" |"):
                raise ValueError("malformed Markdown BOM row")
            row = line[2:-2].split(" | ")
            if len(row) != len(cols) or any(_markdown_cell(unescape(cell)) != cell for cell in row):
                raise ValueError("unsupported Markdown BOM cell")
            rows.append(tuple(map(unescape,row)))
            offset += 1
        tables[section] = rows
        offset += 1
    if offset < len(lines):
        raise ValueError("unexpected Markdown BOM content")
    return tables


def _check(id_, state, actual, method, required=True):
    return {"check_id":id_, "requirement_id":id_, "status":state, "actual":actual,
            "required":required, "expected":"consistent and complete when required", "method":method}


def _missing_information(manifest):
    missing = []
    for key,part in sorted(manifest.parts.items()):
        required = set(part.get("required_fields",[]))
        if part["classification"] == "MAKE":
            required.add("material")
        unavailable = sorted(field for field in required if field not in part)
        if part["classification"] == "BUY" and not (
            {"manufacturer","manufacturer_part_number"} <= part.keys()
            or {"supplier","supplier_part_number"} <= part.keys()
        ):
            unavailable.append("complete manufacturer/MPN or supplier/part-number pair")
        if unavailable:
            missing.append({**_identity(key), "missing":unavailable})
    return missing


def _source_checks(manifest):
    values = []
    for key,path in sorted(manifest.sources.items()):
        ref = manifest.parts[key]["source"]
        row = {**_identity(key), **ref}
        try:
            raw = _path(path).read_bytes()
            row["observed_sha256"] = _digest(raw)
            if row["observed_sha256"] != ref["sha256"]:
                row["status"] = "FAIL"
            elif path.suffix.lower() == ".json":
                document = _json(raw)
                matches = isinstance(document, dict) and all(document.get(k) == v for k,v in _identity(key).items())
                row["status"] = "PASS" if matches else "FAIL"
                row["identity_method"] = "Reopened source JSON part_number and revision"
            else:
                row["status"] = "PASS"
                row["identity_method"] = "Explicit manifest identity binding and exact source bytes"
        except FileNotFoundError:
            row["status"] = "NOT_CHECKED"
            row["reason"] = "Reference file unavailable"
        except ValueError as error:
            row["status"] = "FAIL"
            row["reason"] = str(error)
        except OSError as error:
            row["status"] = "ERROR"
            row["reason"] = type(error).__name__
        values.append(row)
    states = {v["status"] for v in values}
    state = next((s for s in ("ERROR","FAIL","NOT_CHECKED") if s in states),
                 "PASS" if values else "NOT_APPLICABLE")
    return _check("component_sources",state,values,"Safe root, local SHA-256 and source identity",bool(values))


def _decimal_equal(actual, expected):
    return actual is None if expected is None else (
        isinstance(actual,str) and bool(re.fullmatch(DECIMAL,actual))
        and Fraction(actual)==Fraction(expected))


def _inspect_json(manifest, bom):
    """Validate the emitted data against independent quantities and rational arithmetic."""
    header = (REPORT_VERSION, manifest.data["project_id"], manifest.data["revision"], STATUS, manifest.sha256)
    head_fields = ("schema_version","project_id","revision","document_status","manifest_sha256")
    structure = set(bom) == (set(head_fields) | {"assembly_manifest","items","assembly_instances","totals"})
    if not structure or tuple(bom[k] for k in head_fields) != header \
            or _json_bytes(bom["assembly_manifest"]) != _json_bytes(manifest.data):
        raise ValueError("BOM identity, manifest hash or source values differ")
    counts = _independent_quantities(manifest)
    leaves, assemblies = _parts_of(manifest)
    amounts = _independent_amounts(manifest, counts, leaves)
    expected_assemblies = [{**_identity(k), "quantity":counts[k],"units":"EA"} for k in assemblies]
    if _json_bytes(bom["assembly_instances"]) != _json_bytes(expected_assemblies) or len(bom["items"]) != len(leaves):
        raise ValueError("assembly instances or consolidated leaf count differ")
    for i,(item,key) in enumerate(zip(bom["items"],leaves,strict=True),1):
        fields = {"item":i, **_identity(key),"quantity":counts[key],"units":"EA",
                  "classification":manifest.parts[key]["classification"]}
        if set(item) != fields.keys() | {"extended_cost","extended_mass_kg"} or any(
                type(item[k]) is not type(v) or item[k]!=v for k,v in fields.items()):
            raise ValueError("component identity, revision, classification or rolled-up quantity differs")
        for unit, ext in (("unit_cost","extended_cost"),("unit_mass_kg","extended_mass_kg")):
            if not _decimal_equal(item[ext],amounts[unit][0].get(key)):
                raise ValueError(f"incorrect {ext} for {key}")
    if set(bom["totals"]) != {"cost","mass_kg"}:
        raise ValueError("unexpected BOM totals")
    for unit,label in (("unit_cost","cost"),("unit_mass_kg","mass_kg")):
        known,subtotal = amounts[unit]
        total = bom["totals"][label]
        complete = len(known)==len(leaves)
        if (set(total)!={"known_subtotal","total","complete"} or total["complete"] is not complete
                or not _decimal_equal(total["known_subtotal"],subtotal)
                or not _decimal_equal(total["total"],subtotal if complete else None)):
            raise ValueError(f"incorrect {label} subtotal or completeness")
    return {"leaf_quantities":[{**_identity(k),"quantity":counts[k]} for k in leaves],
            "assembly_instances":expected_assemblies,
            "known_cost_subtotal":amounts["unit_cost"][1],
            "known_mass_subtotal_kg":amounts["unit_mass_kg"][1]}


def _overall(checks):
    required = {check["status"] for check in checks if check["required"]}
    return next((state for state in ("ERROR","FAIL","NOT_CHECKED") if state in required), "PASS")


def _inspect(manifest, directory, previous):
    checks = []
    artifacts = {}
    payloads = {}
    for name in OUTPUTS:
        try:
            raw = _path(directory / name).read_bytes()
            payloads[name] = raw
            artifacts[name] = _digest(raw)
        except FileNotFoundError:
            checks.append(_check("present-"+name, "NOT_CHECKED", name, "Reopen expected BOM artifact"))
        except (ValueError, OSError) as error:
            checks.append(_check("present-"+name, "ERROR", str(error), "Safely open BOM artifact"))
    bom = None
    if "bom.json" in payloads:
        try:
            parsed = _json(payloads["bom.json"])
            actual = _inspect_json(manifest,parsed)
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            checks.append(_check("model_reconciliation","FAIL",str(error),"Independently verify graph and rational totals"))
        else:
            bom = parsed
            checks.append(_check("model_reconciliation","PASS",actual,"Independent incoming-edge rollup and rational totals"))
    if bom is not None:
        tables = _tables(manifest,bom)
        for filename in ("bom.csv","bom.md"):
            if filename not in payloads:
                continue
            try:
                text = payloads[filename].decode("utf-8")
                if filename.endswith(".csv"):
                    reader = csv.reader(StringIO(text,newline=""),strict=True)
                    expected = [[row.get(field,"") for field in CSV_HEADER] for row in _csv_rows(tables)]
                    passed = next(reader,[]) == list(CSV_HEADER) and list(reader) == expected
                else:
                    passed = _read_markdown(text)==tables
                if not passed:
                    raise ValueError("reopened cells or records differ")
                checks.append(_check("consistency-"+filename,"PASS",sum(map(len,tables.values())),
                                     "Reopen and compare with independently reconciled JSON"))
            except (ValueError, csv.Error) as error:
                checks.append(_check("consistency-"+filename,"FAIL",str(error),"Parse and compare BOM records"))
    missing = _missing_information(manifest)
    checks.append(_check("component_information","NOT_CHECKED" if missing else "PASS",missing,
                         "Classification and explicit component requirements"))
    checks.append(_source_checks(manifest))
    if previous is not None:
        try:
            prior = _json(previous)
            paths = [a["path"] for a in prior["artifacts"]]
            matches = (len(paths)==len(set(paths))==len(OUTPUTS)
                       and {a["path"]:a["sha256"] for a in prior["artifacts"]}==artifacts
                       and prior["manifest"]["sha256"]==manifest.sha256
                       and prior["project_id"]==manifest.data["project_id"]
                       and prior["revision"]==manifest.data["revision"]
                       and prior["run_id"]==directory.name)
        except (ValueError, TypeError, KeyError, AttributeError):
            matches = False
        checks.append(_check("saved_evidence","PASS" if matches else "FAIL",matches,
                             "Compare saved manifest and artifact hashes with exact reopened bytes"))
    return {
        "schema_version":REPORT_VERSION, "project_id":manifest.data["project_id"],
        "revision":manifest.data["revision"],"run_id":directory.name,
        "deliverable_type":"bom","document_status":STATUS,
        "checked_at_utc":datetime.now(timezone.utc).isoformat(),"software":{"python":sys.version.split()[0]},
        "manifest":{"path":manifest.path.name,"sha256":manifest.sha256},
        "artifacts":[{"path":name,"sha256":artifacts[name],"format":name.rsplit(".",1)[1].upper()}
                     for name in OUTPUTS if name in artifacts],
        "results":checks,"overall_result":_overall(checks),
        "limitations":[
            "Draft BOM; manufacturing approval and purchasing decisions require separate review.",
            "EA only, one currency, no conversion or automated quotations.",
            "Assembly-level cost and mass are retained in source data and excluded from leaf totals.",
        ],
    }


def inspect_bom(assembly_manifest, artifacts):
    """Independently reopen a run directory, including its saved hash evidence if present."""
    manifest = _read_manifest(assembly_manifest)
    directory = _path(artifacts)
    if not directory.is_dir():
        raise ValueError("artifacts must name a BOM run directory")
    evidence = _path(directory / "inspection.json")
    previous = evidence.read_bytes() if evidence.exists() else None
    report = _inspect(manifest,directory,previous)
    if previous is None:
        report["results"].append(_check("saved_evidence", "NOT_CHECKED", None,
                                        "Locate saved manifest and artifact hashes"))
        report["overall_result"] = _overall(report["results"])
    return report


@dataclass(frozen=True)
class BomResult:
    directory: Path
    report: dict

    @property
    def exit_code(self):
        return {"PASS":0,"FAIL":1,"ERROR":2,"NOT_CHECKED":3}[self.report["overall_result"]]


def generate_bom(assembly_manifest, output):
    """Write draft BOM artifacts to a unique run directory and return inspection evidence."""
    manifest = _read_manifest(assembly_manifest)
    root = _path(output)
    if not root.is_dir():
        raise ValueError("output must be an existing directory")
    bom = _build_bom(manifest)
    tables = _tables(manifest,bom)
    directory = root / uuid4().hex
    directory.mkdir()
    (directory/"bom.json").write_bytes(_json_bytes(bom))
    with (directory/"bom.csv").open("x",encoding="utf-8",newline="") as stream:
        writer = csv.DictWriter(stream,CSV_HEADER,quoting=csv.QUOTE_ALL)
        writer.writeheader()
        writer.writerows(_csv_rows(tables))
    (directory/"bom.md").write_bytes(_markdown(tables).encode())
    report = _inspect(manifest,directory,None)
    try:
        stable = _digest(_path(manifest.path).read_bytes()) == manifest.sha256
    except (ValueError,OSError):
        stable = False
    if not stable:
        report["results"].append(_check("manifest_stability","ERROR",False,"Re-hash manifest after generation"))
        report["overall_result"] = "ERROR"
    (directory/"inspection.json").write_bytes(_json_bytes(report))
    return BomResult(directory,report)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args(argv)
    try:
        result = generate_bom(args.manifest,args.output)
    except (OSError,ValueError) as error:
        print(f"bom_generator: {error}",file=sys.stderr)
        return 2
    print(result.directory)
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
