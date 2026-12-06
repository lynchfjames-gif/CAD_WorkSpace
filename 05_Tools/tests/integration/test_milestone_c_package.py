"""Simulated Gate C-B acceptance through genuine Windows filesystem promotion."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import json
import shutil
import threading

import pytest

from cad_core import config, release_v2
from cad_core.config import load_project_v2, record_for, v2_json
from cad_core.release import GateError
from cad_core.reporting import utc_now
from cad_core.utils import digest, json_bytes

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "05_Tools/tests/fixtures"
PROJECT = "C4-SIM"
REVIEWER = "Synthetic test reviewer"


def write(root, name, value):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value if isinstance(value, bytes) else json_bytes(value))
    return path


def contract(root, authority, *, change=None):
    """Build only synthetic project input and a temporary, separately rooted authority."""
    root.mkdir()
    (authority / "approvals/revision-a").mkdir(parents=True)
    factory = b"""import cadquery as cq
from fixture_dimensions import plate_size
def build_model():
    x, y, z = plate_size()
    return cq.Workplane("XY").box(x, y, z).faces(">Z").workplane().pushPoints(
        [(i, j) for i in (-40, 40) for j in (-20, 20)]).hole(6.5)
"""
    helper = b"""from pathlib import Path
def plate_size():
    return tuple(int(v) for v in Path(__file__).with_name("dimensions.txt").read_text().split())
"""
    write(root, "src/model.py", factory)
    write(root, "src/fixture_dimensions.py", helper)
    write(root, "src/dimensions.txt", b"100 60 8")
    requirement = v2_json((ROOT / "02_Experiments/EXP-001_Mounting_Plate/validation/requirements.v1.2.json").read_bytes())
    write(root, "validation/geometry.json", requirement | {"project_id": PROJECT, "revision": "A"})
    drawing = v2_json((FIXTURES / "drawing_plate.json").read_bytes())
    write(root, "engineering/drawing.json", drawing | {"project_id": PROJECT, "revision": "A"})
    part = write(root, "engineering/component.json", {"part_number": "PLATE", "revision": "A"})
    assembly = {"schema_version": "1.0", "project_id": PROJECT, "revision": "A",
                "root": {"part_number": "PLATE", "revision": "A"}, "occurrences": [],
                "components": [{"part_number": "PLATE", "revision": "A", "classification": "MAKE",
                                "description": "Synthetic plate", "material": "Synthetic material",
                                "source": {"scope": "project", "path": part.name,
                                           "identity": {"part_number": "PLATE", "revision": "A"},
                                           "sha256": digest(part.read_bytes())}}]}
    write(root, "engineering/bom.json", assembly)
    stack = v2_json((FIXTURES / "tolerance_stack.json").read_bytes())
    dimensional_source = write(root, "engineering/reference-source.txt",
                               b"Synthetic test dimensional source for the three axial dimensions.\n")
    for term in stack["contributors"]:
        term["source"]["sha256"] = digest(dimensional_source.read_bytes())
    write(root, "engineering/tolerance.json", stack | {"project_id": PROJECT, "revision": "A"})
    data = v2_json((ROOT / "03_Templates/Project_Config.v2.json").read_bytes())
    data.update(project_id=PROJECT, revision="A", status="VALIDATED",
                geometry_requirements=record_for(root, "validation/geometry.json"),
                geometry={"engine": "cadquery", "factory": "build_model", "source": "src/model.py",
                          "source_dependencies": [{"role": "module", "path": "src/fixture_dimensions.py"},
                                                  {"role": "resource", "path": "src/dimensions.txt"}]})
    for oid, obligation in data["deliverable_obligations"].items():
        obligation["specification"] = record_for(root, f"engineering/{oid}.json")
    data["deliverable_obligations"]["drawing"]["formats"] = drawing["formats"]
    if change:
        change(root, data)
    path = write(root, "project-v2.json", data)
    records = [record_for(root, data["geometry"]["source"], root="project", role="factory"),
               *(record_for(root, dep["path"], root="project", role=dep["role"])
                 for dep in data["geometry"]["source_dependencies"]),
               record_for(ROOT, "requirements-lock.txt", root="workspace", role="dependency_lock"),
               record_for(root, "validation/geometry.json", root="project", role="geometry_requirements")]
    for obligation in data["deliverable_obligations"].values():
        if obligation["applicability"] == "EXCLUDED":
            records.append(record_for(root, obligation["exclusion"]["path"], root="project", role="exclusion"))
        else:
            records.append(record_for(root, obligation["specification"]["path"], root="project", role="specification"))
            if obligation["type"] == "bom":
                records.append(record_for(root, "engineering/component.json", root="project", role="component_reference"))
            elif obligation["type"] == "tolerance":
                records.append(record_for(root, "engineering/reference-source.txt", root="project", role="dimensional_reference"))
    registration = {"schema_version": "2.0", "project_id": PROJECT, "revision": "A", "project_root": str(root),
                    "configuration": record_for(root, path.name), "release_scope": data["release_scope"],
                    "obligations": data["deliverable_obligations"], "distribution": data["distribution"],
                    "reviewers": [REVIEWER], "approval_directory": "approvals/revision-a",
                    "registered_by": "Synthetic registration administrator", "registered_at_utc": utc_now(),
                    "approved_inputs": records}
    write(authority, "registrations/project-a.json", registration)
    return path


def approval(project, package, **changes):
    when = utc_now()
    checks = ["manufacturing_intent", "discipline/drawing", "layout/drawing",
              "discipline/bom", "discipline/tolerance"]
    value = {"schema_version": "2.0", "project_id": project.project_id, "revision": project.revision,
             "package_id": package.manifest["package_id"], "manifest_sha256": digest(package.manifest_bytes),
             "reviewer": REVIEWER, "decision_at_utc": when, "decision": "APPROVE",
             "release_scope": package.manifest["release_scope"], "distribution": package.manifest["distribution"],
             "review_dispositions": [{"review_id": key, "reviewer": REVIEWER, "decision": "APPROVE",
                                      "decided_at_utc": when} for key in checks], "test_only": True}
    value.update(changes)
    return write(project.authority, "approvals/revision-a/test.json", value)


@pytest.fixture(scope="module")
def baseline(tmp_path_factory):
    temp = tmp_path_factory.mktemp("cad-v2-accepted-fixture")
    path = contract(temp / "project", temp / "authority")
    project = load_project_v2(path, _test_authority=temp / "authority")
    draft = release_v2.create_geometry_draft(project)
    selections = {oid: release_v2.generate_deliverable(project, draft.directory.name, oid).name
                  for oid in project.config["deliverable_obligations"]}
    package = release_v2.finalize_package(project, draft.directory.name, selections)
    return temp, draft, package, selections


@pytest.fixture
def ready(baseline, tmp_path):
    """Reuse immutable successful bytes. Re-register their isolated location and rebind the sealer records."""
    temp, old_draft, old_package, selections = baseline
    new_root = tmp_path / "project"
    new_authority = tmp_path / "authority"
    shutil.copytree(temp / "project", new_root)
    shutil.copytree(temp / "authority", new_authority)
    registration = new_authority / "registrations/project-a.json"
    raw = v2_json(registration.read_bytes())
    raw["project_root"] = str(new_root)
    registration.write_bytes(json_bytes(raw))
    project = load_project_v2(new_root / "project-v2.json", _test_authority=new_authority)
    for original in (old_draft, old_package):
        folder = project.draft / original.directory.name
        snapshot = folder / "inputs/scope-registration.json"
        snapshot.write_bytes(registration.read_bytes())
        binding = record_for(folder, "inputs/scope-registration.json")
        geometry = folder / "geometry-draft.json"
        geometry_data = v2_json(geometry.read_bytes())
        geometry_data["scope_registration"] = binding
        geometry.write_bytes(json_bytes(geometry_data))
        if original is old_package:
            manifest_file = folder / "manifest.json"
            manifest = v2_json(manifest_file.read_bytes())
            manifest["scope_registration"] = binding
            manifest["geometry_draft"] = record_for(folder, "geometry-draft.json")
            for item in manifest["inventory"]:
                if item["path"] in (binding["path"], "geometry-draft.json"):
                    item.update(record_for(folder,item["path"]))
            manifest_file.write_bytes(json_bytes(manifest))
    return project, old_draft.directory.name, old_package.directory.name, selections


def test_cb01_cb23_real_complete_simulated_promotion(ready):
    project, _, package_id, _ = ready
    verified = release_v2.verify_package_v2(project, package_id)
    decision = approval(project, verified)
    target = release_v2.promote_v2(project, package_id, decision)
    assert target == project.released / "A"
    assert release_v2._read_tree(target) == (verified.files | {"approval.json": decision.read_bytes()})


def test_cb02_legacy_project_and_simulated_release(tmp_path):
    experiment = ROOT / "02_Experiments/EXP-001_Mounting_Plate"
    from cad_export import main
    from cad_core.config import load_project
    from cad_core.release import SCOPE, promote
    root = tmp_path / "v1"
    for name in ("project.json", "src/mounting_plate.py", "validation/requirements.v1.2.json"):
        write(root, name, (experiment/name).read_bytes())
    path = root/"project.json"
    assert main(["--project", str(path), "--mode", "draft"]) == 0
    legacy = load_project(path)
    draft, = legacy.draft.iterdir()
    approvals = write(root,"test.json",{"schema_version":"1.0","project_id":legacy.project_id,"revision":"A",
                     "decision":"APPROVE","reviewer":REVIEWER,"release_scope":SCOPE,"approved_at_utc":utc_now(),
                     "manifest_sha256":digest((draft/"manifest.json").read_bytes()),"test_only":True})
    assert promote(legacy,draft.name,approvals,_simulated=True).is_dir()


def test_cb03_geometry_draft_independent_measurement_and_provenance(baseline):
    _, draft, _, _ = baseline
    assert {row["role"] for row in draft.manifest["artifacts"]} == {"STEP", "STL"}
    step = v2_json((draft.directory/"evidence/step-inspection.json").read_bytes())
    mesh = v2_json((draft.directory/"evidence/stl-inspection.json").read_bytes())
    assert step["overall_result"] == mesh["overall_result"] == "PASS"
    assert step["measurements"]["volume"] == pytest.approx(46938.141683)
    assert set(draft.manifest["observed_source_files"]) == {
        "src/model.py","src/fixture_dimensions.py","src/dimensions.txt"}


def test_cb04_explicit_selections_and_sealed_package(ready):
    project, draft_id, package_id, selections = ready
    with pytest.raises(ValueError, match="exactly one"):
        release_v2.finalize_package(project, draft_id, {"drawing": selections["drawing"]})
    with pytest.raises(ValueError, match="exactly one"):
        release_v2.finalize_package(project, draft_id, selections | {"extra": "foreign"})
    package = release_v2.verify_package_v2(project, package_id)
    assert not project.released.exists() and set(package.manifest["obligations"]) == set(selections)
    assert release_v2._read_tree(package.directory) == package.files


@pytest.mark.parametrize("field", ["draft_id", "revision", "project_id"])
def test_cb05_foreign_drawing_run(ready, field):
    project, draft, _, selections = ready
    path = project.draft/"work"/draft/"drawing"/selections["drawing"]/"evidence.json"
    value = v2_json(path.read_bytes())
    value[field] = "FOREIGN"
    path.write_bytes(json_bytes(value))
    with pytest.raises(ValueError, match="independent verification"):
        release_v2.finalize_package(project, draft, selections)


def test_cb06_missing_required_drawing_format(ready):
    project, draft, _, selections = ready
    (project.draft/"work"/draft/"drawing"/selections["drawing"]/"drawing.pdf").unlink()
    with pytest.raises((OSError, ValueError)):
        release_v2.finalize_package(project, draft, selections)


def test_cb05_forged_drawing_radius_fails_semantic_inspection(ready):
    project, draft, _, selections = ready
    folder = project.draft/"work"/draft/"drawing"/selections["drawing"]
    svg = folder/"drawing.svg"
    before = svg.read_bytes()
    changed = before.replace(b'r="3.25"', b'r="3.75"', 1)
    assert changed != before
    svg.write_bytes(changed)
    evidence = folder/"evidence.json"
    data = v2_json(evidence.read_bytes())
    next(row for row in data["artifacts"] if row["format"] == "SVG").update(record_for(folder, "drawing.svg"))
    evidence.write_bytes(json_bytes(data))
    with pytest.raises(ValueError, match="SVG projected geometry"):
        release_v2.finalize_package(project, draft, selections)


def failing_obligation(tmp_path, oid, edit):
    def change(root, data):
        spec = root/data["deliverable_obligations"][oid]["specification"]["path"]
        value = v2_json(spec.read_bytes())
        edit(value)
        spec.write_bytes(json_bytes(value))
        data["deliverable_obligations"][oid]["specification"] = record_for(root, spec.relative_to(root).as_posix())
    project = load_project_v2(contract(tmp_path/"project", tmp_path/"authority", change=change),
                              _test_authority=tmp_path/"authority")
    return project, release_v2.create_geometry_draft(project)


def test_cb07_incomplete_bom_is_blocking(tmp_path):
    project,draft = failing_obligation(tmp_path,"bom",lambda x:x["components"][0].pop("material"))
    with pytest.raises(GateError) as error:
        release_v2.generate_deliverable(project,draft.directory.name,"bom")
    assert error.value.code == 3


def test_cb08_worst_case_failure_even_with_qualified_statistics(tmp_path):
    def edit(value):
        value["acceptance"]["minimum"]="0.090"
        value["statistics"]={"independence":"declared_independent","basis":"Synthetic test",
                             "interval_sigma":3,"variables":{name:{"centered":True,"standard_deviation":"0.005",
                             "distribution":"normal"} for name in ("housing","bearing","spacer")},
                             "monte_carlo":{"seed":12,"samples":1000}}
    project,draft = failing_obligation(tmp_path,"tolerance",edit)
    with pytest.raises(GateError) as failure:
        release_v2.generate_deliverable(project,draft.directory.name,"tolerance")
    assert failure.value.code == 1
    report, = (project.draft/"work"/draft.directory.name/"tolerance").rglob("tolerance-report.json")
    calculated = v2_json(report.read_bytes())["calculations"]
    assert calculated["rss"]["status"] == "PASS" and calculated["monte_carlo"]["nonconforming_draws"] == 0


def test_cb09_unsupported_mandatory_drawing_is_blocking(tmp_path):
    project,draft = failing_obligation(tmp_path,"drawing",
                                      lambda x:x.update(required_checks=["general_curve_equivalence"]))
    with pytest.raises(GateError) as failure:
        release_v2.generate_deliverable(project,draft.directory.name,"drawing")
    assert failure.value.code == 3


def test_cb10_changed_obligations_break_independent_registration(ready):
    project,_,_,_ = ready
    changed = v2_json(project.path.read_bytes())
    del changed["deliverable_obligations"]["bom"]
    project.path.write_bytes(json_bytes(changed))
    with pytest.raises(ValueError,match="stale|scope"):
        load_project_v2(project.path,_test_authority=project.authority)


def exclude_bom(root, data, reviewer=REVIEWER):
    record={"schema_version":"2.0","project_id":PROJECT,"revision":"A","obligation_id":"bom",
            "reviewer":reviewer,"decision":"EXCLUDE","reason":"Synthetic test disposition","decided_at_utc":utc_now()}
    write(root,"engineering/bom-exclusion.json",record)
    data["deliverable_obligations"]["bom"]={"type":"bom","applicability":"EXCLUDED",
                                            "exclusion":record_for(root,"engineering/bom-exclusion.json")}


def test_cb11_unauthorized_exclusion_rejected(tmp_path):
    path=contract(tmp_path/"project",tmp_path/"authority",
                  change=lambda root,data:exclude_bom(root,data,"Not registered"))
    with pytest.raises(ValueError,match="exclusion"):
        load_project_v2(path,_test_authority=tmp_path/"authority")


def test_registered_exclusion_blocks_generation(tmp_path):
    path=contract(tmp_path/"project",tmp_path/"authority",change=exclude_bom)
    project=load_project_v2(path,_test_authority=tmp_path/"authority")
    draft=release_v2.create_geometry_draft(project)
    with pytest.raises(ValueError,match="excluded"):
        release_v2.generate_deliverable(project,draft.directory.name,"bom")


@pytest.mark.parametrize("name",["src/fixture_dimensions.py","engineering/reference-source.txt","validation/geometry.json"])
def test_cb12_changed_live_input_rejected(ready,name):
    project,_,package,_=ready
    data=project.root/name
    data.write_bytes(data.read_bytes()+b"\n")
    with pytest.raises(ValueError,match="stale|requirements identity or hash"):
        release_v2.verify_package_v2(project,package)


def test_cb13_undeclared_dynamic_provenance_rejected(tmp_path):
    def edit(root,data):
        write(root,"src/model.py",b"cad = __import__('cadquery')\ndef build_model(): return cad.Workplane().box(1, 1, 1)\n")
    project=load_project_v2(contract(tmp_path/"project",tmp_path/"authority",change=edit),
                            _test_authority=tmp_path/"authority")
    with pytest.raises(GateError,match="dynamic"):
        release_v2.create_geometry_draft(project)


def test_cb14_semantically_forged_evidence_even_with_coherent_hashes(ready):
    project,_,package,_=ready
    folder=project.draft/package
    evidence=folder/"evidence/drawing/evidence.json"
    value=v2_json(evidence.read_bytes())
    value["results"][0]["actual"]="A fabricated PASS"
    evidence.write_bytes(json_bytes(value))
    manifest_path=folder/"manifest.json"
    manifest=v2_json(manifest_path.read_bytes())
    record=record_for(folder,"evidence/drawing/evidence.json")
    manifest["obligations"]["drawing"]["evidence"]=record
    for item in manifest["inventory"]:
        if item["path"]==record["path"]:
            item.update(record)
    manifest_path.write_bytes(json_bytes(manifest))
    with pytest.raises(ValueError,match="independent verification"):
        release_v2.verify_package_v2(project,package)


def test_cb15_artifact_altered_after_finalization(ready):
    project,_,package,_=ready
    file=project.draft/package/"geometry/candidate.step"
    file.write_bytes(file.read_bytes()+b" ")
    with pytest.raises(ValueError,match="inventory or artifact bytes"):
        release_v2.verify_package_v2(project,package)


def test_cb16_stripped_v2_config_cannot_use_legacy_loader(ready,monkeypatch):
    project,_,_,_=ready
    monkeypatch.setattr(config,"AUTHORITY_ROOT",project.authority)
    legacy=v2_json((ROOT/"02_Experiments/EXP-001_Mounting_Plate/project.json").read_bytes())
    stripped=write(project.root,"renamed-legacy.json",legacy|{"project_id":"ALIAS","revision":"B"})
    with pytest.raises(ValueError,match="registered v2"):
        config.load_project(stripped)


@pytest.mark.parametrize("changes",[{"manifest_sha256":"0"*64},{"package_id":"foreign"},{"revision":"B"},
                                    {"release_scope":"manufacturing_step_stl"},{"reviewer":"Foreign"},
                                    {"decision_at_utc":"2000-01-01T00:00:00Z"},{"distribution":[]},
                                    {"review_dispositions":[]},{"schema_version":"1.0"}])
def test_cb17_bad_approval_binding(ready,changes):
    project,_,package,_=ready
    verified=release_v2.verify_package_v2(project,package)
    with pytest.raises(GateError) as failure:
        release_v2.verify_human_approval_v2(verified,approval(project,verified,**changes))
    assert failure.value.code==4


def test_cb18_test_only_and_missing_approval_rejected(ready,monkeypatch):
    project,_,package,_=ready
    verified=release_v2.verify_package_v2(project,package)
    decision=approval(project,verified)
    with pytest.raises(GateError):
        release_v2.verify_human_approval_v2(verified,decision.with_name("missing.json"))
    monkeypatch.setattr(config,"AUTHORITY_ROOT",project.authority)
    production=replace(verified,project=replace(project,simulated=False))
    with pytest.raises(GateError, match="invalid human approval"):
        release_v2.verify_human_approval_v2(production,decision)
    with pytest.raises(GateError):
        release_v2.verify_human_approval_v2(verified,approval(project,verified,decision="REJECT"))


def test_cb19_unexpected_inventory_and_junction_rejected(ready,tmp_path):
    from _winapi import CreateJunction
    project,_,package,_=ready
    target=project.draft/package
    other=tmp_path/"outside"
    other.mkdir()
    link=target/"junction"
    CreateJunction(str(other),str(link))
    try:
        with pytest.raises(ValueError,match="linked"):
            release_v2.verify_package_v2(project,package)
    finally:
        link.rmdir()
    write(target,"unsolicited.txt",b"unexpected")
    with pytest.raises(ValueError,match="inventory"):
        release_v2.verify_package_v2(project,package)


def test_cb20_existing_release_is_immutable(ready):
    project,_,package,_=ready
    verified=release_v2.verify_package_v2(project,package)
    decision=approval(project,verified)
    protected=write(project.released/"A","existing.txt",b"protected")
    with pytest.raises(GateError,match="already exists"):
        release_v2.promote_v2(project,package,decision)
    assert protected.read_bytes()==b"protected"


def test_cb21_real_concurrent_windows_rename_has_one_winner(ready,monkeypatch):
    project,_,package,_=ready
    verified=release_v2.verify_package_v2(project,package)
    decision=approval(project,verified)
    barrier=threading.Barrier(2,timeout=60)
    actual=release_v2._publish

    def publish(staged,target):
        barrier.wait()
        actual(staged,target)

    monkeypatch.setattr(release_v2,"_publish",publish)
    def run():
        try:
            return release_v2.promote_v2(project,package,decision)
        except (OSError,GateError):
            return None
    with ThreadPoolExecutor(2) as executor:
        results=list(executor.map(lambda _:run(),range(2)))
    assert results.count(project.released/"A")==1 and results.count(None)==1
    assert release_v2._read_tree(project.released/"A")==verified.files|{"approval.json":decision.read_bytes()}


def test_cb22_interrupted_staging_never_exposes_revision(ready,monkeypatch):
    project,_,package,_=ready
    verified=release_v2.verify_package_v2(project,package)
    decision=approval(project,verified)
    def interruption(staged,target):
        assert (staged/"approval.json").is_file() and not target.exists()
        raise OSError("simulated interruption before rename")
    monkeypatch.setattr(release_v2,"_publish",interruption)
    with pytest.raises(OSError,match="interruption"):
        release_v2.promote_v2(project,package,decision)
    assert not (project.released/"A").exists() and list(project.released.iterdir())==[]


def test_cb24_fresh_legend_and_external_inventory(ready):
    from drawing_generator import generate_drawing
    project,draft,package,_=ready
    verified=release_v2.verify_package_v2(project,package)
    controlled=verified.files["deliverables/drawing/drawing.svg"]
    assert release_v2.build_deliverable.__module__=="cad_core.deliverables"
    assert "CONTROLLED DRAWING — PACKAGE AUTHORIZATION REQUIRED".encode() in controlled
    assert "DRAFT — NOT RELEASED".encode() not in controlled
    assert b"NOT FOR MANUFACTURE" not in controlled
    v1_drawing=generate_drawing(project.draft/draft/"geometry/candidate.step",
                                project.root/"engineering/drawing.json",project.root)
    assert "DRAFT — NOT RELEASED".encode() in (v1_drawing.directory/"drawing.svg").read_bytes()
    assert set(verified.manifest["distribution"])=={"STEP","drawing/PDF"}
    assert "DRAFT — NOT RELEASED".encode() in verified.files["deliverables/drawing/drawing.dxf"]
