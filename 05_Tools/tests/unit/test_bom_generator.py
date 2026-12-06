"""Portable acceptance of the C.2 manifest, output and independent inspector."""

from copy import deepcopy
import csv
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import pytest

import bom_generator as bom


ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "05_Tools/tests/fixtures/assembly_manifest.json"


def nested():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def single():
    data = nested()
    item = next(p for p in data["components"] if p["part_number"] == "PLATE")
    return {**data, "root":{"part_number":"PLATE","revision":"A"}, "components":[item], "occurrences":[]}


def save(tmp_path, data):
    path = tmp_path / "assembly.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def generate(tmp_path, data):
    path = save(tmp_path,data)
    result = bom.generate_bom(path,tmp_path)
    document = json.loads((result.directory/"bom.json").read_text(encoding="utf-8"))
    return path,result,document


def check(report, identifier):
    return next(row for row in report["results"] if row["check_id"]==identifier)


def test_single_part_has_one_leaf_and_no_assembly(tmp_path):
    _,result,doc = generate(tmp_path,single())
    assert result.exit_code==0
    assert doc["items"]==[{"item":1,"part_number":"PLATE","revision":"A","classification":"MAKE",
                         "quantity":1,"units":"EA","extended_cost":"2.35","extended_mass_kg":"0.125"}]
    assert doc["assembly_instances"]==[]


def test_flat_assembly(tmp_path):
    data = nested()
    data["components"] = [p for p in data["components"] if p["part_number"] not in {"BRACKET-CELL","PLATE","WASHER"}]
    data["occurrences"] = [r for r in data["occurrences"] if r["id"].startswith("ROOT-FASTENER")]
    _,result,doc = generate(tmp_path,data)
    assert result.exit_code==0
    assert [(i["revision"],i["quantity"]) for i in doc["items"]]==[("A",1),("B",2)]
    assert doc["totals"]["cost"]["total"]=="0.60"
    assert doc["totals"]["mass_kg"]["total"]=="0.019"


def test_nested_rollup_and_separate_assembly_instances(tmp_path):
    _,result,doc = generate(tmp_path,nested())
    assert result.exit_code==0
    assert [(i["part_number"],i["revision"],i["quantity"]) for i in doc["items"]]==[
        ("FASTENER","A",7),("FASTENER","B",2),("PLATE","A",2),("WASHER","A",6)]
    assert [(i["part_number"],i["quantity"]) for i in doc["assembly_instances"]]==[
        ("BRACKET-CELL",2),("SENSOR-BRACKET",1)]
    assert doc["totals"]["mass_kg"]=={"known_subtotal":"0.311","total":"0.311","complete":True}


def test_exact_decimal_and_unknown_cost_stay_distinct(tmp_path):
    _,result,doc = generate(tmp_path,nested())
    assert result.exit_code==0
    assert doc["items"][0]["extended_cost"]=="0.70"
    assert doc["items"][-1]["extended_cost"] is None
    assert doc["totals"]["cost"]=={"known_subtotal":"5.90","total":None,"complete":False}


def test_missing_mass_skips_only_unknown_contribution(tmp_path):
    data = nested()
    del data["components"][2]["unit_mass_kg"]
    _,result,doc = generate(tmp_path,data)
    assert result.exit_code==0
    assert doc["totals"]["mass_kg"]=={"known_subtotal":"0.061","total":None,"complete":False}
    assert doc["items"][2]["extended_mass_kg"] is None


def test_cycle_is_rejected_before_creating_run(tmp_path):
    data = nested()
    edge = deepcopy(data["occurrences"][0])
    edge.update(id="BACK-EDGE", parent=edge["child"], child=edge["parent"])
    data["occurrences"].append(edge)
    path = save(tmp_path,data)
    with pytest.raises(ValueError,match="circular"):
        bom.generate_bom(path,tmp_path)
    assert list(tmp_path.iterdir())==[path]


def test_disconnected_part_yields_ambiguous_root(tmp_path):
    data = single()
    data["components"].append({**data["components"][0],"part_number":"EXTRA"})
    with pytest.raises(ValueError,match="ambiguous root"):
        generate(tmp_path,data)


def test_unresolved_component_revision_rejected(tmp_path):
    data = nested()
    data["occurrences"][1]["child"]["revision"] = "Z"
    with pytest.raises(ValueError,match="unknown parent or child"):
        generate(tmp_path,data)


@pytest.mark.parametrize("quantity,units", [(0,"EA"),(-2,"EA"),(1.5,"EA"),(True,"EA"),(1,"KG")])
def test_invalid_quantity_or_units(tmp_path,quantity,units):
    data = nested()
    data["occurrences"][0].update(quantity=quantity,units=units)
    with pytest.raises(ValueError,match="quantity must be"):
        generate(tmp_path,data)


def test_incomplete_make_buy_and_explicit_purchasing_checks(tmp_path):
    data = nested()
    del data["components"][2]["material"]
    del data["components"][3]["supplier_part_number"]
    data["components"][5]["required_fields"] = ["unit_cost"]
    _,result,_ = generate(tmp_path,data)
    assert result.exit_code==3
    missing = check(result.report,"component_information")
    assert missing["status"]=="NOT_CHECKED"
    assert {item["part_number"] for item in missing["actual"]}=={"PLATE","FASTENER","WASHER"}


def test_conflicting_component_definitions(tmp_path):
    data = single()
    data["components"].append({**data["components"][0],"part_number":"plate","description":"Conflict"})
    with pytest.raises(ValueError,match="conflicting component"):
        generate(tmp_path,data)


def test_conflicting_occurrence_identifiers(tmp_path):
    data = nested()
    data["occurrences"].append({**data["occurrences"][0],"quantity":3})
    with pytest.raises(ValueError,match="conflicting occurrence"):
        generate(tmp_path,data)


@pytest.mark.parametrize("raw", [
    '{"project_id":"A","project_id":"B"}', '{"schema_version":NaN}', '{"schema_version":Infinity}', '{',
])
def test_malformed_duplicate_or_nonfinite_json(tmp_path, raw):
    path = tmp_path/"bad.json"
    path.write_text(raw)
    with pytest.raises(ValueError):
        bom.generate_bom(path,tmp_path)


def test_invalid_schema_version(tmp_path):
    data = single() | {"schema_version":"2.0"}
    with pytest.raises(ValueError,match="schema version"):
        generate(tmp_path,data)


def test_currency_required_with_explicit_cost(tmp_path):
    data = single()
    del data["currency"]
    with pytest.raises(ValueError,match="require one declared currency"):
        generate(tmp_path,data)


def test_cost_arithmetic_preserves_combined_decimal_precision(tmp_path):
    data = nested()
    data["components"][2]["unit_cost"] = "123456789012345678901234567890.01"
    data["components"][3]["unit_cost"] = "0.000000000000000000000000000001"
    _,result,doc = generate(tmp_path,data)
    assert result.exit_code == 0
    assert doc["totals"]["cost"]["known_subtotal"] == "246913578024691357802469135780.520000000000000000000000000007"


def test_output_and_item_order_are_deterministic(tmp_path):
    data = nested()
    _,_,first = generate(tmp_path,data)
    data["components"].reverse()
    data["occurrences"].reverse()
    _,_,second = generate(tmp_path,data)
    assert first["items"]==second["items"]
    assert first["assembly_instances"]==second["assembly_instances"]


def test_csv_markdown_and_json_round_trip(tmp_path):
    path,result,doc = generate(tmp_path,nested())
    report = bom.inspect_bom(path,result.directory)
    assert report["overall_result"]=="PASS"
    assert check(report,"consistency-bom.csv")["status"]=="PASS"
    assert check(report,"consistency-bom.md")["status"]=="PASS"
    with (result.directory/"bom.csv").open(encoding="utf-8",newline="") as stream:
        rows = list(csv.DictReader(stream))
    summary = next(row for row in rows if row["record"]=="SUMMARY")
    assert summary["cost_basis"]=="synthetic" and summary["cost_total"]==""
    assert doc["assembly_manifest"]==nested()


@pytest.mark.parametrize("description", ["=2+2", "  @SUM(1,2)", "-1+2", "+1+2", "＝2+2", "'=2+2", "<script> A | B"])
def test_csv_safe_and_canonical_json_unmodified(tmp_path,description):
    data = single()
    data["components"][0]["description"] = description
    path,result,doc = generate(tmp_path,data)
    assert doc["assembly_manifest"]["components"][0]["description"]==description
    with (result.directory/"bom.csv").open(encoding="utf-8",newline="") as stream:
        row = next(r for r in csv.DictReader(stream) if r["record"]=="ITEM")
    assert row["description"]==("'" + description if description.lstrip().startswith(("=","@","-","+","＝","'")) else description)
    assert bom.inspect_bom(path,result.directory)["overall_result"]=="PASS"
    assert "<script>" not in (result.directory/"bom.md").read_text(encoding="utf-8")


def source_data(tmp_path, *, scope="project"):
    source = tmp_path/"plate_source.json"
    source.write_text('{"part_number":"PLATE","revision":"A"}',encoding="utf-8")
    data = single()
    data["components"][0]["source"] = {
        "scope":scope,"path":source.name,"sha256":sha256(source.read_bytes()).hexdigest(),
        "identity":{"part_number":"PLATE","revision":"A"}}
    return data,source


def test_source_and_artifact_exact_hashes_and_staleness(tmp_path):
    data,source = source_data(tmp_path)
    path,result,_ = generate(tmp_path,data)
    assert check(result.report,"component_sources")["status"]=="PASS"
    assert result.report["manifest"]["sha256"]==sha256(path.read_bytes()).hexdigest()
    for artifact in result.report["artifacts"]:
        assert artifact["sha256"]==sha256((result.directory/artifact["path"]).read_bytes()).hexdigest()
    source.write_text('{"part_number":"PLATE","revision":"B"}')
    report = bom.inspect_bom(path,result.directory)
    assert report["overall_result"]=="FAIL"
    assert check(report,"component_sources")["status"]=="FAIL"


def test_exact_identity_checked_even_with_correct_source_hash(tmp_path):
    data,source = source_data(tmp_path)
    source.write_text('{"part_number":"PLATE","revision":"B"}')
    data["components"][0]["source"]["sha256"] = sha256(source.read_bytes()).hexdigest()
    _,result,_ = generate(tmp_path,data)
    assert check(result.report,"component_sources")["status"]=="FAIL"


def test_workspace_library_reference(tmp_path,monkeypatch):
    workspace = tmp_path/"workspace"
    library = workspace/"04_Component_Library"
    library.mkdir(parents=True)
    data,source = source_data(library,scope="workspace")
    data["components"][0]["source"]["path"] = "04_Component_Library/"+source.name
    monkeypatch.setattr(bom,"WORKSPACE",workspace)
    _,result,_ = generate(tmp_path,data)
    assert result.exit_code==0


@pytest.mark.parametrize("name",["../plate.json","C:/plate.json","/plate.json","folder\\part.json","NUL.json"])
def test_unsafe_paths_are_rejected(tmp_path,name):
    data,_ = source_data(tmp_path)
    data["components"][0]["source"]["path"] = name
    with pytest.raises(ValueError,match="safe|unsafe|outside"):
        generate(tmp_path,data)


def test_workspace_reference_outside_library_rejected(tmp_path,monkeypatch):
    data,_ = source_data(tmp_path,scope="workspace")
    monkeypatch.setattr(bom,"WORKSPACE",tmp_path)
    with pytest.raises(ValueError,match="outside"):
        generate(tmp_path,data)


def test_reinspection_fails_for_tampered_quantities(tmp_path):
    path,result,doc = generate(tmp_path,nested())
    doc["items"][0]["quantity"] = 8
    (result.directory/"bom.json").write_text(json.dumps(doc))
    report = bom.inspect_bom(path,result.directory)
    assert check(report,"model_reconciliation")["status"]=="FAIL"
    assert check(report,"saved_evidence")["status"]=="FAIL"


def test_reinspection_fails_for_tampered_markdown(tmp_path):
    path,result,_ = generate(tmp_path,single())
    markdown = result.directory/"bom.md"
    markdown.write_text(markdown.read_text(encoding="utf-8").replace("2.35","2.36"),encoding="utf-8")
    report = bom.inspect_bom(path,result.directory)
    assert check(report,"consistency-bom.md")["status"]=="FAIL"


def test_missing_required_evidence_is_incomplete(tmp_path):
    path,result,_ = generate(tmp_path,single())
    (result.directory/"inspection.json").unlink()
    report = bom.inspect_bom(path,result.directory)
    assert report["overall_result"]=="NOT_CHECKED"


def test_cli_unique_runs(tmp_path):
    path = save(tmp_path,single())
    command = [sys.executable,"-B",str(ROOT/"05_Tools/bom_generator.py"),"--manifest",str(path),"--output",str(tmp_path)]
    first,second = [subprocess.run(command,capture_output=True,text=True,timeout=15) for _ in range(2)]
    assert first.returncode==second.returncode==0
    assert first.stdout!=second.stdout
    assert (Path(first.stdout.strip())/"inspection.json").is_file()
