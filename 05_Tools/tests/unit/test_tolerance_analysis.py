"""Portable analytical acceptance of linear tolerance studies."""

from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import pytest

import tolerance_analysis as tolerance


FIXTURE = Path(__file__).resolve().parents[1]/"fixtures/tolerance_stack.json"
SOURCE = b"Synthetic C.3 reference. Housing 60.00 -0.05/+0.05; bearing 40.00 -0.03/+0.03; spacer 19.80 -0.02/+0.04.\n"


def definition():
    return json.loads(FIXTURE.read_text())


def specify(directory, value=None):
    path = directory/"stack.json"
    path.write_text(json.dumps(definition() if value is None else value),encoding="utf-8")
    (directory/"reference-source.txt").write_bytes(SOURCE)
    return path


def one_term(nominal, lower, upper, coefficient=1, limits=(-100,100)):
    spec = definition()
    spec["contributors"] = [dict(spec["contributors"][0],nominal=nominal,lower_deviation=lower,
                                 upper_deviation=upper,coefficient=coefficient)]
    spec["acceptance"] = dict(zip(("minimum","maximum"),limits))
    return spec


def statistics(monte_carlo=False):
    value = {"independence":"declared_independent","basis":"Explicit synthetic independent variables",
             "interval_sigma":3,"variables":{
             "housing":{"centered":True,"standard_deviation":"0.02","distribution":"normal"},
             "bearing":{"centered":True,"standard_deviation":"0.01","distribution":"normal"},
             "spacer":{"centered":True,"standard_deviation":"0.03","distribution":"normal"},
             }}
    if monte_carlo:
        value["monte_carlo"]={"samples":50000,"seed":9529}
    return value


def check(report, key):
    return next(item for item in report["results"] if item["check_id"]==key)


def test_approved_independent_axial_reference():
    worst = tolerance.analyze_stack(definition())["worst_case"]
    expected = {"nominal_mm":"0.200","minimum_mm":"0.080","maximum_mm":"0.300",
                "lower_deviation_mm":"-0.120","upper_deviation_mm":"0.100","total_variation_mm":"0.220",
                "lower_margin_mm":"0.030","upper_margin_mm":"0.050","acceptance_margin_mm":"0.030"}
    assert {key:Decimal(worst[key]) for key in expected} == {key:Decimal(value) for key,value in expected.items()}
    assert worst["acceptance"]=="PASS"


@pytest.mark.parametrize("coefficient,lower,upper,expect",[
    (2,"-0.2","0.2",(10,9.6,10.4)),
    (-2,"-0.1","0.3",(-10,-10.6,-9.8)),
    (1,"0","0.25",(5,5,5.25)),
    (-1,"-0.4","0",(-5,-5,-4.6)),
])
def test_coefficients_and_worst_case_endpoints(coefficient,lower,upper,expect):
    result = tolerance.analyze_stack(one_term("5",lower,upper,coefficient))["worst_case"]
    assert tuple(Decimal(result[key]) for key in ("nominal_mm","minimum_mm","maximum_mm")) == tuple(
        Decimal(str(value)) for value in expect)


@pytest.mark.parametrize("n,lower,upper,state",[
    (1,0,1,"POSITIVE_CLEARANCE"),(0,0,0,"CONTACT_BOUNDARY"),
    (1,-1,1,"CONTACT_BOUNDARY"),(-1,-1,1,"CONTACT_BOUNDARY"),
    (-1,-1,0,"INTERFERENCE"),(0,-1,1,"SPANS_CLEARANCE_AND_INTERFERENCE"),
])
def test_clearance_classification(n,lower,upper,state):
    assert tolerance.analyze_stack(one_term(n,lower,upper))["worst_case"]["clearance"]==state


def test_inclusive_exact_acceptance_and_positive_clearance_failure():
    value = one_term("0.2","-0.1","0.1",limits=("0.1","0.3"))
    assert tolerance.analyze_stack(value)["worst_case"]["acceptance"]=="PASS"
    value["acceptance"]["minimum"]="0.100000000000000000000000000001"
    result = tolerance.analyze_stack(value)["worst_case"]
    assert result["clearance"]=="POSITIVE_CLEARANCE"
    assert result["acceptance"]=="FAIL" and Decimal(result["acceptance_margin_mm"])==Decimal("-1e-30")


def test_exact_arithmetic_with_large_asymmetric_cancellation():
    value = definition()
    value["contributors"][0]["nominal"]="100000000000000000000000000000000000000000000000060.00"
    value["contributors"][1]["nominal"]="100000000000000000000000000000000000000000000000040.00"
    assert Decimal(tolerance.analyze_stack(value)["worst_case"]["minimum_mm"])==Decimal(".08")


def test_repeated_variable_cancels_before_ranges_and_variance():
    value = one_term("5","-1","2")
    term = deepcopy(value["contributors"][0])
    term.update(id="opposite",coefficient=-1)
    value["contributors"].append(term)
    value["statistics"] = statistics()
    value["statistics"]["variables"] = {"housing":value["statistics"]["variables"]["housing"]}
    result = tolerance.analyze_stack(value)
    assert Decimal(result["worst_case"]["total_variation_mm"])==0
    assert result["contributors"]==[{"variable_id":"housing","sensitivity":"0",
                                    "range_contribution_mm":"0","percent_of_variation":None}]
    assert result["rss"]["standard_deviation_mm"]=="0"


def test_repeated_variable_keeps_one_correlated_range():
    value = one_term("5","-1","2")
    value["contributors"].append(dict(value["contributors"][0],id="repeat",coefficient=2))
    result = tolerance.analyze_stack(value)
    assert Decimal(result["worst_case"]["minimum_mm"])==12
    assert Decimal(result["worst_case"]["maximum_mm"])==21


def test_conflicting_repeated_variable_definition_rejected():
    value = one_term("5","-1","2")
    value["contributors"].append(dict(value["contributors"][0],id="repeat",upper_deviation=4))
    with pytest.raises(ValueError,match="repeated physical variable"):
        tolerance.analyze_stack(value)


def test_one_source_cannot_be_assigned_two_statistical_identities():
    value = one_term("5","-1","2")
    value["contributors"].append(dict(value["contributors"][0],id="repeat",variable_id="other"))
    with pytest.raises(ValueError,match="source characteristic"):
        tolerance.analyze_stack(value)


def test_independent_rss_and_contributor_rankings():
    value = definition() | {"statistics":statistics()}
    result = tolerance.analyze_stack(value)
    rss = result["rss"]
    assert rss["status"]=="PASS"
    assert float(rss["mean_mm"])==pytest.approx(.2)
    assert float(rss["standard_deviation_mm"])==pytest.approx(.0014**.5)
    assert [row["variable_id"] for row in rss["variance_contributions"]]==["spacer","housing","bearing"]
    assert [row["variable_id"] for row in result["contributors"]]==["housing","bearing","spacer"]
    assert float(rss["variance_contributions"][0]["percent_of_variance"])==pytest.approx(900/14)


@pytest.mark.parametrize("change",["independence","standard_deviation","contradictory_mean","interval"])
def test_required_unqualified_statistics_stays_incomplete(tmp_path,change):
    spec = definition() | {"statistics":statistics(),"required_method":"worst_case_and_rss"}
    if change=="independence":
        spec["statistics"]["independence"]="dependent"
    elif change=="standard_deviation":
        del spec["statistics"]["variables"]["bearing"]["standard_deviation"]
    elif change=="contradictory_mean":
        spec["statistics"]["variables"]["bearing"]["mean"]=41
    else:
        del spec["statistics"]["interval_sigma"]
    result = tolerance.generate_tolerance_report(specify(tmp_path,spec),tmp_path)
    assert result.exit_code==3
    assert check(result.report,"rss")["status"]=="NOT_CHECKED"


def test_rss_and_sampling_cannot_override_worst_case_failure(tmp_path):
    spec = definition() | {"statistics":statistics(True),"required_method":"worst_case_and_rss"}
    spec["acceptance"]["minimum"]="0.090"
    result = tolerance.generate_tolerance_report(specify(tmp_path,spec),tmp_path)
    assert check(result.report,"rss")["status"]=="PASS"
    assert check(result.report,"monte_carlo")["required"] is False
    assert result.exit_code==1


def test_normal_monte_carlo_reproducible_and_matches_analytical_moments():
    spec = definition() | {"statistics":statistics(True)}
    a = tolerance.analyze_stack(spec)["monte_carlo"]
    b = tolerance.analyze_stack(spec)["monte_carlo"]
    assert a==b and a["random_generator"]=="NumPy PCG64"
    assert a["mean_mm"]==pytest.approx(.2,abs=.001)
    assert a["standard_deviation_mm"]==pytest.approx(.0014**.5,rel=.03)
    assert a["quantiles_mm"]==pytest.approx([.2-1.96*.0014**.5,.2,.2+1.96*.0014**.5],abs=.003)
    assert a["estimated_nonconformance"]==pytest.approx(.000061,abs=.00035)


def test_uniform_sampling_is_bounded_and_mean_is_correct():
    spec = one_term(10,-1,1,limits=(9,11))
    spec["statistics"] = {"independence":"declared_independent","basis":"synthetic bounded input","interval_sigma":2,
                          "variables":{"housing":{"mean":10,"standard_deviation":"0.577350269189626",
                                                  "distribution":"uniform","minimum":9,"maximum":11}},
                          "monte_carlo":{"samples":10000,"seed":314}}
    result = tolerance.analyze_stack(spec)["monte_carlo"]
    assert result["status"]=="PASS" and result["nonconforming_draws"]==0
    assert result["mean_mm"]==pytest.approx(10,abs=.02)
    assert result["standard_deviation_mm"]==pytest.approx(1/3**.5,rel=.04)


def test_normal_is_not_truncated_at_drawing_tolerances():
    spec = one_term(10,"-0.01","0.01",limits=("9.99","10.01"))
    spec["statistics"] = {"independence":"declared_independent","basis":"synthetic normal input","interval_sigma":2,
                          "variables":{"housing":{"centered":True,"standard_deviation":"0.10","distribution":"normal"}},
                          "monte_carlo":{"samples":4000,"seed":314}}
    result = tolerance.analyze_stack(spec)["monte_carlo"]
    assert result["estimated_nonconformance"] > .8


def test_sampling_constant_at_exact_boundary_is_conforming():
    spec = one_term("0.1",0,0,coefficient=3,limits=("0.3","0.3"))
    spec["statistics"] = {
        "independence":"declared_independent","basis":"Synthetic exact constant","interval_sigma":2,
        "variables":{"housing":{"centered":True,"standard_deviation":0,"distribution":"normal"}},
        "monte_carlo":{"samples":20,"seed":1},
    }
    result = tolerance.analyze_stack(spec)["monte_carlo"]
    assert result["status"]=="PASS" and result["nonconforming_draws"]==0


@pytest.mark.parametrize("value", [float("nan"),float("inf"),"NaN",False,"1e2"])
def test_invalid_input_values(value):
    with pytest.raises(ValueError):
        tolerance.analyze_stack(one_term(value,0,0))


@pytest.mark.parametrize("bad", ['{"schema_version":"1.0","schema_version":"1.0"}','{"value":NaN}','{'])
def test_malformed_or_duplicate_input_json(tmp_path,bad):
    file = tmp_path/"bad.json"
    file.write_text(bad)
    with pytest.raises(ValueError):
        tolerance.generate_tolerance_report(file,tmp_path)


@pytest.mark.parametrize("edit",[
    {"schema_version":"2.0"},{"units":"in"},{"acceptance":{"minimum":3,"maximum":2}},
])
def test_rejects_unsupported_stack_contract(edit):
    with pytest.raises(ValueError):
        tolerance.analyze_stack(definition()|edit)


def test_rejects_inconsistent_bounds_and_zero_coefficient():
    with pytest.raises(ValueError,match="coefficient or deviation"):
        tolerance.analyze_stack(one_term(5,1,2))
    with pytest.raises(ValueError,match="coefficient or deviation"):
        tolerance.analyze_stack(one_term(5,-1,2,coefficient=0))


@pytest.mark.parametrize("path",["../outside.txt","C:/outside.txt","shared\\ref.txt","NUL.txt"])
def test_unsafe_source_reference(path):
    value=definition()
    value["contributors"][0]["source"]["path"]=path
    with pytest.raises(ValueError,match="path"):
        tolerance.analyze_stack(value)


def test_missing_source_remains_not_checked(tmp_path):
    value=definition()
    del value["contributors"][0]["source"]
    result=tolerance.generate_tolerance_report(specify(tmp_path,value),tmp_path)
    assert result.exit_code==3
    assert check(result.report,"source_integrity")["status"]=="NOT_CHECKED"


def test_traceability_and_independent_reinspection(tmp_path):
    path=specify(tmp_path,definition()|{"statistics":statistics(True)})
    result=tolerance.generate_tolerance_report(path,tmp_path)
    assert result.exit_code==0,result.report
    report=tolerance.inspect_tolerance_result(path,result.directory)
    assert report["overall_result"]=="PASS"
    assert report["input"]["sha256"]==sha256(path.read_bytes()).hexdigest()
    assert check(report,"markdown_consistency")["status"]=="PASS"
    assert check(report,"saved_evidence")["status"]=="PASS"
    assert all(a["sha256"]==sha256((result.directory/a["path"]).read_bytes()).hexdigest() for a in report["artifacts"])


def test_source_hash_mismatch_is_failure(tmp_path):
    path=specify(tmp_path)
    result=tolerance.generate_tolerance_report(path,tmp_path)
    (tmp_path/"reference-source.txt").write_text("Different bytes")
    report=tolerance.inspect_tolerance_result(path,result.directory)
    assert check(report,"source_integrity")["status"]=="FAIL"


@pytest.mark.parametrize("target",["worst_case","contributors","rss","monte_carlo"])
def test_numerical_tampering_detected(tmp_path,target):
    path=specify(tmp_path,definition()|{"statistics":statistics(True)})
    result=tolerance.generate_tolerance_report(path,tmp_path)
    artifact=result.directory/"tolerance-report.json"
    content=json.loads(artifact.read_text())
    calculation=content["calculations"][target]
    if target=="contributors":
        calculation[0]["sensitivity"]="2"
    elif target=="worst_case":
        calculation["minimum_mm"]="0.09"
    else:
        calculation["mean_mm"]="10"
    artifact.write_text(json.dumps(content))
    report=tolerance.inspect_tolerance_result(path,result.directory)
    assert check(report,"reopened_calculations")["status"]=="FAIL"
    assert check(report,"saved_evidence")["status"]=="FAIL"


def test_markdown_tampering_detected(tmp_path):
    path=specify(tmp_path)
    result=tolerance.generate_tolerance_report(path,tmp_path)
    artifact=result.directory/"tolerance-report.md"
    artifact.write_text(artifact.read_text(encoding="utf-8").replace("0.08","0.09"),encoding="utf-8")
    report=tolerance.inspect_tolerance_result(path,result.directory)
    assert check(report,"markdown_consistency")["status"]=="FAIL"


def test_cli_unique_runs(tmp_path):
    path=specify(tmp_path)
    command=[sys.executable,"-B",str(Path(tolerance.__file__)),"--stack",str(path),"--output",str(tmp_path)]
    a,b=[subprocess.run(command,capture_output=True,text=True,timeout=10) for _ in range(2)]
    assert a.returncode==b.returncode==0,a.stderr+b.stderr
    assert a.stdout!=b.stdout
    assert (Path(a.stdout.strip())/"inspection.json").exists()
