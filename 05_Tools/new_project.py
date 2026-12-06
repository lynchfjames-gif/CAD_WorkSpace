"""Create a neutral, revision A CAD project scaffold."""

import argparse
from collections.abc import Mapping
import json
from pathlib import Path
import re
import shutil
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
from cad_core.utils import parse_json, relative_path


ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "03_Templates"
PROJECT_ROOTS = {"project": "01_Projects", "experiment": "02_Experiments"}
PREFIXES = {"project": "PRJ", "experiment": "EXP"}
DIRECTORIES = (
    "requirements", "prompts", "src", "cad", "exports", "drawings",
    "validation", "references", "bom", "analysis", "revisions",
)
TEMPLATE_FILES = {
    "requirements/Design_Requirements.md": "Design_Requirements.md",
    "prompts/CAD_Prompt.md": "CAD_Prompt.md",
    "src/model.py": "Model_Stub.py",
    "validation/Inspection_Requirements_Draft.md": "Inspection_Requirements_Draft.md",
    "revisions/Revision_Log.md": "Revision_Log.md",
}
INTENTS = ("drawings", "bom", "tolerance_analysis")


def _identity(value):
    if not isinstance(value, str) or not re.fullmatch(r"(PRJ|EXP)-[0-9]{3,76}", value, re.I):
        raise ValueError("expected PRJ- or EXP- followed by at least three digits")
    prefix, digits = value.upper().split("-")
    return prefix, int(digits)


def _safe_destination(destination):
    destination = Path(destination).absolute()
    current = Path(destination.anchor)
    for part in destination.parts[1:]:
        current = relative_path(current, part)
    if not destination.name or not destination.parent.is_dir():
        raise ValueError("destination must have an existing parent directory")
    return destination


def _occupied(parent):
    identities = set()
    for entry in parent.iterdir():
        if entry.is_symlink() or entry.is_junction():
            raise ValueError(f"linked entry prevents a complete ID scan: {entry}")
        if not entry.is_dir():
            continue
        config = relative_path(entry, "project.json")
        if config.is_file():
            value = parse_json(config.read_bytes()).get("project_id")
            # Older schema 1.0 projects can use non-PRJ/EXP tokens.
            if isinstance(value, str) and re.match(r"^(PRJ|EXP)-", value, re.I):
                identities.add(_identity(value))
    return identities


def _collection_ids(parent):
    collections = [ROOT / name for name in PROJECT_ROOTS.values()]
    if parent not in collections:
        collections = [parent]
    return set.union(*(_occupied(collection) for collection in collections))


def next_id(parent: str | Path, project_type: str) -> str:
    """Suggest the lowest unused positive ID in the selected collection."""
    prefix = PREFIXES[project_type]
    parent = _safe_destination(Path(parent) / "placeholder").parent
    occupied = _collection_ids(parent)
    number = 1
    while (prefix, number) in occupied:
        number += 1
    return f"{prefix}-{number:03d}"


def create_project(config: Mapping, destination: str | Path, *, dry_run: bool = False) -> Path:
    """Create a scaffold using project_id, project_name and optional deliverable_intent."""
    if not isinstance(config, Mapping):
        raise ValueError("project config must be a mapping")
    project_id = config.get("project_id")
    identity = _identity(project_id)
    project_id = project_id.upper()
    name = config.get("project_name")
    if not isinstance(name, str) or not name.strip() or not name.isprintable():
        raise ValueError("expected a nonempty, single-line project name")
    intent = config.get("deliverable_intent", {})
    if (not isinstance(intent, dict) or intent.keys() - set(INTENTS)
            or any(type(value) is not bool for value in intent.values())):
        raise ValueError("deliverable intent requires boolean drawings, bom or tolerance_analysis flags")
    destination = _safe_destination(destination)
    parent = destination.parent
    lock_name = ".new-project-in-progress"
    if destination.name.casefold() == lock_name:
        raise ValueError("destination name is reserved for project creation")
    for project_type, collection in PROJECT_ROOTS.items():
        if parent == ROOT / collection and identity[0] != PREFIXES[project_type]:
            raise ValueError("project ID prefix must match the destination collection")
    payload = parse_json((TEMPLATES / "Project_Config.json").read_bytes())
    payload.update(project_id=project_id, project_name=name, deliverable_intent=dict(intent))
    contents = {target: (TEMPLATES / source).read_text(encoding="utf-8")
                for target, source in TEMPLATE_FILES.items()}
    contents["requirements/Design_Requirements.md"] = contents[
        "requirements/Design_Requirements.md"
    ].replace("CAD-XXXX", project_id).replace("**Project Name:**", f"**Project Name:** {name}", 1)
    contents["revisions/Revision_Log.md"] = contents["revisions/Revision_Log.md"].replace(
        "**Project:** TBD", f"**Project:** {project_id}", 1
    )
    contents["README.md"] = (
        f"# {project_id} {name}\n\nRevision A · CONCEPT\n\n"
        "Define the design and obtain requirements approval before controlled export.\n"
    )
    contents["project.json"] = json.dumps(payload, indent=2) + "\n"

    def check_available():
        if any(entry.name.casefold() == destination.name.casefold() for entry in parent.iterdir()):
            raise FileExistsError(f"destination already exists: {destination}")
        if identity in _collection_ids(parent):
            raise ValueError(f"project ID already exists: {project_id}")

    if dry_run:
        check_available()
        return destination

    # The exclusive workspace-local directory serializes generators in this collection.
    # An interrupted run leaves only an unpublished staging directory.
    lock = relative_path(parent, lock_name)
    lock.mkdir()
    try:
        check_available()
        staged = lock / "project"
        staged.mkdir()
        for directory in DIRECTORIES:
            (staged / directory).mkdir()
        for target, content in contents.items():
            (staged / target).write_text(content, encoding="utf-8")
        check_available()
        staged.rename(destination)  # Windows rename refuses an existing target.
    finally:
        shutil.rmtree(lock)
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id")
    parser.add_argument("--name")
    parser.add_argument("--type", choices=PROJECT_ROOTS, default="project")
    parser.add_argument("--next-id", action="store_true", help="suggest an unused ID without reserving it")
    for intent in INTENTS:
        parser.add_argument("--" + intent.replace("_", "-"), action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    parent = ROOT / PROJECT_ROOTS[args.type]
    try:
        if args.next_id:
            if args.id or args.name or any(getattr(args, intent) for intent in INTENTS):
                parser.error("--next-id is a standalone query")
            print(next_id(parent, args.type))
            return 0
        if not args.id or not args.name:
            parser.error("--id and --name are required for project creation")
        if _identity(args.id)[0] != PREFIXES[args.type]:
            parser.error("--id prefix must match --type")
        slug = re.sub(r"[^A-Za-z0-9_-]+", "_", args.name).strip("_-")[:80]
        destination = parent / (args.id.upper() + ("_" + slug if slug else ""))
        config = {
            "project_id": args.id,
            "project_name": args.name,
            "deliverable_intent": {intent: getattr(args, intent) for intent in INTENTS},
        }
        result = create_project(config, destination, dry_run=args.dry_run)
        print(f"{'Would create' if args.dry_run else 'Created'} {result}")
        return 0
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
