"""Analyze and independently inspect draft linear dimensional tolerance stacks."""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from fractions import Fraction
from hashlib import sha256
from html import escape
import json
import math
from pathlib import Path, PureWindowsPath
import re
import sys
from uuid import uuid4


STATUS = "DRAFT — NOT RELEASED"
OUTPUTS = ("tolerance-report.json", "tolerance-report.md")
LIMITATIONS = [
    "Only signed one-dimensional linear chains in millimeters are supported.",
    "RSS and finite-sample estimates do not establish engineering acceptance or process capability.",
    "No structural, press-fit stress, bearing life, thermal, elastic, GD&T or 3D analysis is performed.",
    "A source hash establishes exact bytes; its engineering interpretation requires human review.",
]
ZERO = Decimal(0)


def digest(data):
    return sha256(data).hexdigest()


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError(f"nonfinite JSON number: {value}")


def read_json(data):
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_pairs,
                      parse_float=Decimal, parse_constant=reject_constant)


def json_ready(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, dict):
        return {key: json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_ready(item) for item in value]
    return value


def write_json(value):
    return (json.dumps(json_ready(value), indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()


def fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() <= set(required) | set(optional):
        raise ValueError("missing or unexpected stack fields")


def identity(value):
    if (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", value)
            or value.endswith(".") or PureWindowsPath(value).is_reserved()):
        raise ValueError("invalid study or source identity")
    return value


def text(value):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError("expected nonempty printable study text")
    return value


def number(value):
    if type(value) not in (str, int, float, Decimal) or (
            isinstance(value, str) and not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", value)):
        raise ValueError("expected an exact decimal value")
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("nonfinite decimal value")
    return result


def local_path(raw):
    path = Path(raw).absolute()
    current = Path(path.anchor)
    for component in path.parts[1:]:
        if (component in (".", "..") or component.endswith((" ", "."))
                or re.search(r'[:<>"|?*\x00-\x1F]', component)
                or PureWindowsPath(component).is_reserved()):
            raise ValueError("unsafe path component")
        current /= component
        if current.is_symlink() or current.is_junction():
            raise ValueError("linked paths are unsupported")
    return current


def source_path(raw, root):
    if (not isinstance(raw, str) or any(mark in raw for mark in (":", "\\"))
            or any(piece in ("", ".", "..") for piece in raw.split("/"))):
        raise ValueError("expected a safe project-relative source path")
    base = root if root is not None else Path.cwd()
    path = local_path(base.joinpath(*raw.split("/")))
    if not path.is_relative_to(base):
        raise ValueError("source path escapes the stack directory")
    return path


@dataclass(frozen=True)
class Stack:
    spec: dict
    variables: dict
    terms: list
    limits: tuple
    root: Path | None


def validate_stack(spec, root=None):
    fields(spec, ("schema_version","project_id","revision","study_id","units",
                  "contributors","acceptance","required_method"), ("statistics",))
    if spec["schema_version"] != "1.0" or spec["units"] != "mm":
        raise ValueError("unsupported schema version or units")
    for field in ("project_id","revision","study_id"):
        identity(spec[field])
    if spec["required_method"] not in ("worst_case", "worst_case_and_rss"):
        raise ValueError("unsupported required analysis method")
    fields(spec["acceptance"], ("minimum","maximum"))
    limits = tuple(number(spec["acceptance"][key]) for key in ("minimum","maximum"))
    if limits[0] > limits[1]:
        raise ValueError("invalid acceptance interval")
    variables, terms, ids, variable_tokens = {}, [], set(), {}
    if not isinstance(spec["contributors"], list) or not spec["contributors"]:
        raise ValueError("at least one explicit contributor is required")
    for term in spec["contributors"]:
        fields(term, ("id","variable_id","nominal","lower_deviation","upper_deviation","coefficient"),
               ("description","source"))
        name, var = identity(term["id"]), identity(term["variable_id"])
        if name.casefold() in ids or variable_tokens.get(var.casefold(), var) != var:
            raise ValueError("duplicate contributor or ambiguous physical variable identity")
        ids.add(name.casefold())
        variable_tokens[var.casefold()] = var
        if "description" in term:
            text(term["description"])
        nominal, low, high, coefficient = (number(term[key]) for key in
                                           ("nominal","lower_deviation","upper_deviation","coefficient"))
        if not low <= 0 <= high or not coefficient:
            raise ValueError("invalid signed coefficient or deviation bounds")
        reference = term.get("source")
        if "source" in term:
            fields(reference, ("part_number","revision","requirement_id","characteristic_id",
                               "nominal_basis","approval_ref","path","sha256"))
            for key in ("part_number","revision","requirement_id","characteristic_id","approval_ref"):
                identity(reference[key])
            text(reference["nominal_basis"])
            source_path(reference["path"],root)
            if not isinstance(reference["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}",reference["sha256"]):
                raise ValueError("invalid source SHA-256")
        definition = (nominal,low,high,reference)
        if var in variables and variables[var] != definition:
            raise ValueError("conflicting definition for repeated physical variable")
        variables[var] = definition
        terms.append((var,coefficient))
    # One approved characteristic identifies one physical variable.
    known_sources = set()
    for _,_,_,reference in variables.values():
        if reference is not None:
            key = tuple(reference[f].casefold() for f in
                        ("part_number","revision","requirement_id","characteristic_id"))
            if key in known_sources:
                raise ValueError("one source characteristic cannot imply independent physical variables")
            known_sources.add(key)
    if "statistics" in spec:
        validate_statistics(spec["statistics"],variables)
    return Stack(spec,variables,terms,limits,root)


MAX_SAMPLES = 1_000_000


def validate_statistics(statistics, variables):
    fields(statistics, ("independence",), ("basis","interval_sigma","variables","monte_carlo"))
    if statistics["independence"] not in ("declared_independent","unknown","dependent"):
        raise ValueError("invalid independence declaration")
    if "basis" in statistics:
        text(statistics["basis"])
    if "interval_sigma" in statistics and number(statistics["interval_sigma"]) <= 0:
        raise ValueError("statistical interval multiplier must be positive")
    inputs = statistics.get("variables",{})
    if not isinstance(inputs,dict) or not inputs.keys() <= variables.keys():
        raise ValueError("statistical variables must reference known physical variables")
    for item in inputs.values():
        fields(item, (), ("mean","centered","standard_deviation","distribution","minimum","maximum"))
        if "centered" in item and type(item["centered"]) is not bool:
            raise ValueError("centered must be boolean")
        if "mean" in item:
            number(item["mean"])
        if "standard_deviation" in item and number(item["standard_deviation"]) < 0:
            raise ValueError("standard deviation must be nonnegative")
        family = item.get("distribution")
        if family not in (None,"normal","uniform"):
            raise ValueError("unsupported sampling distribution")
        interval = ("minimum" in item, "maximum" in item)
        if any(interval):
            if family != "uniform" or not all(interval) or number(item["minimum"]) >= number(item["maximum"]):
                raise ValueError("uniform distribution requires an increasing explicit interval")
    if "monte_carlo" in statistics:
        config = statistics["monte_carlo"]
        fields(config, ("samples","seed"))
        if (type(config["samples"]) is not int or not 2 <= config["samples"] <= MAX_SAMPLES
                or type(config["seed"]) is not int or not 0 <= config["seed"] < 2**64):
            raise ValueError("sampling requires 2–1000000 draws and an unsigned 64-bit seed")


def decimal_precision(stack):
    values = [*stack.limits, *(coef for _,coef in stack.terms)]
    values.extend(value for definition in stack.variables.values() for value in definition[:3])
    for item in stack.spec.get("statistics",{}).get("variables",{}).values():
        values.extend(number(value) for key,value in item.items() if key not in ("centered","distribution"))
    sigma = stack.spec.get("statistics",{}).get("interval_sigma")
    if sigma is not None:
        values.append(number(sigma))
    point_span = max(0, *(value.adjusted() for value in values)) - min(0, *(value.as_tuple().exponent for value in values))
    return max(50, 4*(point_span+2) + len(stack.terms).bit_length())


def clearance(low, high):
    if low > 0:
        return "POSITIVE_CLEARANCE"
    if high < 0:
        return "INTERFERENCE"
    if low < 0 < high:
        return "SPANS_CLEARANCE_AND_INTERFERENCE"
    return "CONTACT_BOUNDARY"


def worst_case(stack):
    coefficients = dict.fromkeys(stack.variables,ZERO)
    for var,coefficient in stack.terms:
        coefficients[var] += coefficient
    rows = []
    nominal = low = high = ZERO
    for var,(value,lower,upper,_) in stack.variables.items():
        coef = coefficients[var]
        a,b = sorted((coef*lower,coef*upper))
        nominal += coef*value
        low += a
        high += b
        rows.append({"variable_id":var,"sensitivity":coef,"range_contribution_mm":b-a})
    minimum, maximum = nominal+low, nominal+high
    lower_limit, upper_limit = stack.limits
    margins = minimum-lower_limit, upper_limit-maximum
    result = {
        "nominal_mm":nominal,"minimum_mm":minimum,"maximum_mm":maximum,
        "lower_deviation_mm":low,"upper_deviation_mm":high,"total_variation_mm":high-low,
        "lower_margin_mm":margins[0],"upper_margin_mm":margins[1],"acceptance_margin_mm":min(margins),
        "clearance":clearance(minimum,maximum),"acceptance":"PASS" if min(margins)>=0 else "FAIL",
    }
    for row in rows:
        row["percent_of_variation"] = 100*row["range_contribution_mm"]/(high-low) if high != low else None
    rows.sort(key=lambda row:(-row["range_contribution_mm"],row["variable_id"]))
    return result,rows


def incomplete(reason):
    return {"status":"NOT_CHECKED","reason":reason}


def statistical_inputs(stack, rows):
    stats = stack.spec.get("statistics",{})
    if stats.get("independence") != "declared_independent" or not stats.get("basis"):
        return None,"Independence requires an explicit declaration and stated basis."
    coefficients = {row["variable_id"]:row["sensitivity"] for row in rows if row["sensitivity"]}
    supplied = stats.get("variables",{})
    resolved = {}
    for var,coef in coefficients.items():
        item = supplied.get(var,{})
        nominal = stack.variables[var][0]
        mean = number(item["mean"]) if "mean" in item else nominal if item.get("centered") else None
        if mean is None or "standard_deviation" not in item:
            return None,f"{var} requires a mean or centered declaration and explicit standard deviation."
        sd = number(item["standard_deviation"])
        if item.get("centered") and mean != nominal:
            return None,f"{var} mean contradicts the centered declaration."
        if item.get("distribution") == "uniform":
            if "minimum" not in item:
                return None,f"{var} uniform distribution requires both explicit endpoints."
            low,high = number(item["minimum"]),number(item["maximum"])
            theoretical_sd = (high-low)/Decimal(12).sqrt()
            if mean != (low+high)/2 or abs(sd-theoretical_sd) > theoretical_sd*Decimal("1e-12"):
                return None,f"{var} uniform distribution contradicts its declared moments."
        resolved[var] = (coef,mean,sd,item)
    return resolved,None


def rss_analysis(stats, inputs, issue):
    if inputs is None or "interval_sigma" not in stats:
        return incomplete(issue or "An explicit sigma interval is required.")
    mean = sum((coef*mu for coef,mu,_,_ in inputs.values()),ZERO)
    variables = [{"variable_id":var,"variance_mm2":(coef*sd)**2}
                 for var,(coef,_,sd,_) in inputs.items()]
    total = sum((row["variance_mm2"] for row in variables),ZERO)
    for row in variables:
        row["percent_of_variance"] = 100*row["variance_mm2"]/total if total else None
    variables.sort(key=lambda row:(-row["variance_mm2"],row["variable_id"]))
    k = number(stats["interval_sigma"])
    sd = total.sqrt()
    return {"status":"PASS","mean_mm":mean,"standard_deviation_mm":sd,"interval_sigma":k,
            "interval_mm":[mean-k*sd,mean+k*sd],"variance_contributions":variables,
            "interpretation":"Informational mean ± kσ interval; no implied coverage probability."}


def sample_analysis(stats, inputs, issue, limits):
    if "monte_carlo" not in stats:
        return {"status":"NOT_APPLICABLE","reason":"Sampling was not requested."}
    if inputs is None:
        return incomplete(issue)
    config = stats["monte_carlo"]
    for var,(_,_,_,item) in inputs.items():
        family = item.get("distribution")
        if family not in ("normal","uniform") or (family=="uniform" and "minimum" not in item):
            return incomplete(f"{var} requires an explicit supported sampling distribution and parameters.")
    import numpy as np

    rng = np.random.Generator(np.random.PCG64(config["seed"]))
    size = config["samples"]
    deviations = np.zeros(size)
    exact_mean = sum((coef*mean for coef,mean,_,_ in inputs.values()),ZERO)
    try:
        with np.errstate(over="raise",invalid="raise"):
            for var in sorted(inputs):
                coefficient,mean,sd,item = inputs[var]
                deviation_scale = float(abs(coefficient)*sd)
                if sd and not deviation_scale:
                    raise FloatingPointError
                if item["distribution"] == "normal":
                    sampled = rng.normal(0,deviation_scale,size)
                else:
                    low,high = sorted(coefficient*(number(item[key])-mean) for key in ("minimum","maximum"))
                    sampled = rng.uniform(float(low),float(high),size)
                deviations += sampled
            lower,upper = (float(limit-exact_mean) for limit in limits)
            if not all(map(math.isfinite,(lower,upper))) or not np.isfinite(deviations).all():
                raise FloatingPointError
            sample_mean = float(exact_mean)+float(deviations.mean())
            sample_sd = float(deviations.std(ddof=1))
            quantiles = (np.quantile(deviations,[.025,.5,.975],method="linear")+float(exact_mean)).tolist()
            if not all(map(math.isfinite,(sample_mean,sample_sd,*quantiles))):
                raise FloatingPointError
    except (ValueError,OverflowError,FloatingPointError):
        return incomplete("Sampling parameters exceed supported finite floating-point calculations.")
    nonconforming = int(np.count_nonzero((deviations<lower)|(deviations>upper)))
    return {"status":"PASS","samples":size,"seed":config["seed"],"random_generator":"NumPy PCG64",
            "numpy_version":np.__version__,"mean_mm":sample_mean,"standard_deviation_mm":sample_sd,
            "quantile_probabilities":[.025,.5,.975],"quantiles_mm":quantiles,
            "nonconforming_draws":nonconforming,"estimated_nonconformance":nonconforming/size,
            "interpretation":"Finite-sample estimates; normals are unbounded and drawing tolerances do not truncate draws."}


def compute(stack):
    with localcontext() as context:
        context.prec = decimal_precision(stack)
        result,rows = worst_case(stack)
        stats = stack.spec.get("statistics",{})
        inputs,issue = statistical_inputs(stack,rows)
        return {"worst_case":result,"contributors":rows,"rss":rss_analysis(stats,inputs,issue),
                "monte_carlo":sample_analysis(stats,inputs,issue,stack.limits)}


def load_stack(path):
    path = local_path(path)
    if path.suffix.lower() != ".json":
        raise ValueError("stack must be a JSON file")
    raw = path.read_bytes()
    return path, digest(raw), validate_stack(read_json(raw),path.parent)


def analyze_stack(stack_definition):
    """Return the calculated study for a definition mapping or JSON path."""
    stack = validate_stack(stack_definition) if isinstance(stack_definition,dict) else load_stack(stack_definition)[2]
    return json_ready(compute(stack))


def check(name, status, actual, method, required=True):
    return {"check_id":name,"requirement_id":name,"status":status,"actual":actual,
            "expected":"agrees with the approved input and supported method","method":method,
            "required":required}


def source_integrity(stack):
    records = []
    for var,(_,_,_,ref) in sorted(stack.variables.items()):
        entry = {"variable_id":var}
        if ref is None:
            entry.update(status="NOT_CHECKED",reason="Required dimensional source was not supplied.")
        else:
            entry.update(ref)
            try:
                if stack.root is None:
                    entry.update(status="NOT_CHECKED",reason="In-memory studies do not establish a source root.")
                else:
                    actual = digest(source_path(ref["path"],stack.root).read_bytes())
                    entry.update(actual_sha256=actual,status="PASS" if actual==ref["sha256"] else "FAIL")
            except FileNotFoundError:
                entry.update(status="NOT_CHECKED",reason="Required dimensional source unavailable.")
            except OSError as error:
                entry.update(status="ERROR",reason=type(error).__name__)
            except ValueError as error:
                entry.update(status="FAIL",reason=str(error))
        records.append(entry)
    status = overall(records)
    return check("source_integrity",status,records,
                 "Verify a declared approved reference and exact bytes for each physical variable")


def overall(checks):
    return next((state for state in ("ERROR","FAIL","NOT_CHECKED")
                 if any(row["status"]==state and row.get("required",True) for row in checks)),"PASS")


def required_outcomes(stack, calculations, sources):
    return {
        "worst_case_acceptance": calculations["worst_case"]["acceptance"],
        "source_integrity": sources["status"],
        **({"rss":calculations["rss"]["status"]} if stack.spec["required_method"]=="worst_case_and_rss" else {}),
    }


def independent_worst_case(stack, measured):
    """Check exact numbers with rational arithmetic and separate endpoint derivation."""
    definitions = stack.spec["contributors"]
    coefficients = {
        var: sum((Fraction(number(term["coefficient"])) for term in definitions
                  if term["variable_id"]==var), Fraction())
        for var in stack.variables
    }
    intervals = {}
    expected_nominal = Fraction()
    for var,(nominal,low,high,_) in stack.variables.items():
        c = coefficients[var]
        expected_nominal += Fraction(nominal)*c
        left,right = (high,low) if c<0 else (low,high)
        intervals[var] = (c*Fraction(left),c*Fraction(right))
    lower,upper = (sum((row[i] for row in intervals.values()),Fraction()) for i in (0,1))
    minimum,maximum = expected_nominal+lower,expected_nominal+upper
    l_margin = minimum-Fraction(stack.limits[0])
    u_margin = Fraction(stack.limits[1])-maximum
    expected = {
        "nominal_mm":expected_nominal,"minimum_mm":minimum,"maximum_mm":maximum,
        "lower_deviation_mm":lower,"upper_deviation_mm":upper,"total_variation_mm":upper-lower,
        "lower_margin_mm":l_margin,"upper_margin_mm":u_margin,"acceptance_margin_mm":min(l_margin,u_margin),
    }
    actual = measured["worst_case"]
    if set(actual) != expected.keys() | {"clearance","acceptance"} or any(
            Fraction(number(actual[key])) != value for key,value in expected.items()):
        raise ValueError("nominal, endpoints, deviations or acceptance margins differ")
    expected_state = {
        (1,1):"POSITIVE_CLEARANCE", (-1,-1):"INTERFERENCE",
        (-1,1):"SPANS_CLEARANCE_AND_INTERFERENCE",
    }.get(((minimum>0)-(minimum<0),(maximum>0)-(maximum<0)),"CONTACT_BOUNDARY")
    acceptance = "PASS" if Fraction(stack.limits[0])<=minimum<=maximum<=Fraction(stack.limits[1]) else "FAIL"
    if actual["clearance"]!=expected_state or actual["acceptance"]!=acceptance:
        raise ValueError("clearance classification or acceptance differs")
    widths = {var:b-a for var,(a,b) in intervals.items()}
    ranking = sorted(widths,key=lambda var:(-widths[var],var))
    rows = measured["contributors"]
    if [row["variable_id"] for row in rows]!=ranking:
        raise ValueError("contributor order or inventory differs")
    for row,var in zip(rows,ranking,strict=True):
        expected_share = widths[var]*100/(upper-lower) if upper!=lower else None
        if (set(row)!={"variable_id","range_contribution_mm","sensitivity","percent_of_variation"}
                or Fraction(number(row["range_contribution_mm"]))!=widths[var]
                or Fraction(number(row["sensitivity"]))!=coefficients[var]
                or not compare_share(row["percent_of_variation"],expected_share)):
            raise ValueError("contributor sensitivity or variation differs")
    return acceptance, coefficients


def compare_share(actual, expected):
    return actual is None if expected is None else abs(
        Fraction(number(actual))-expected) <= Fraction("1e-30")


def independent_rss(stack, actual, coefficients):
    stats = stack.spec.get("statistics",{})
    # Explicit readiness is shared by the two paths; the calculations below
    # independently accumulate rational signed means and variances.
    inputs,issue = statistical_inputs(stack,[{"variable_id":var,"sensitivity":Decimal(1)}
                                             for var,coef in coefficients.items() if coef])
    if inputs is None or "interval_sigma" not in stats:
        if actual != incomplete(issue or "An explicit sigma interval is required."):
            raise ValueError("RSS readiness does not follow the declared assumptions")
        return
    rss_fields = {"status","mean_mm","standard_deviation_mm","interval_sigma","interval_mm",
                  "variance_contributions","interpretation"}
    if (set(actual) != rss_fields or actual["interpretation"] !=
            "Informational mean ± kσ interval; no implied coverage probability."):
        raise ValueError("RSS report fields differ")
    means, variances = [], {}
    for var,(_,mean,sd,_) in inputs.items():
        coefficient = coefficients[var]
        means.append(coefficient*Fraction(mean))
        variances[var] = coefficient**2*Fraction(sd)**2
    expected_mean = sum(means,Fraction())
    total = sum(variances.values(),Fraction())
    sigma = number(actual["standard_deviation_mm"])
    if (actual["status"]!="PASS" or Fraction(number(actual["mean_mm"]))!=expected_mean
            or sigma<0 or not close_fraction(Fraction(sigma)**2,total)
            or number(actual["interval_sigma"])!=number(stats["interval_sigma"])):
        raise ValueError("RSS mean, standard deviation or interval multiplier differs")
    interval = Fraction(sigma)*Fraction(number(stats["interval_sigma"]))
    if [Fraction(number(value)) for value in actual["interval_mm"]] != [
            expected_mean-interval,expected_mean+interval]:
        # The reporting interval uses the full available Decimal precision.
        if len(actual["interval_mm"])!=2 or not all(close_fraction(
                Fraction(number(value)),expected) for value,expected in zip(
                actual["interval_mm"], (expected_mean-interval,expected_mean+interval))):
            raise ValueError("RSS interval endpoints differ")
    rows = actual["variance_contributions"]
    if [row["variable_id"] for row in rows]!=sorted(variances,key=lambda var:(-variances[var],var)):
        raise ValueError("RSS contributor ranking differs")
    for row in rows:
        value = variances[row["variable_id"]]
        if (Fraction(number(row["variance_mm2"]))!=value
                or not compare_share(row["percent_of_variance"],value*100/total if total else None)):
            raise ValueError("RSS contribution or variance share differs")


def close_fraction(actual, expected):
    return abs(actual-expected) <= max(abs(expected),abs(actual))*Fraction("1e-38")


def draft_payload(stack, input_hash, calculation, sources):
    return json_ready({
        "schema_version":"1.0","project_id":stack.spec["project_id"],"revision":stack.spec["revision"],
        "study_id":stack.spec["study_id"],"units":"mm","document_status":STATUS,
        "input_sha256":input_hash,"definition":stack.spec,"calculations":calculation,
        "required_outcomes":required_outcomes(stack,calculation,sources),
        "limitations":LIMITATIONS,
    })


def markdown(data):
    """Render the numerical results, original assumptions and categorical outcomes."""
    case = data["calculations"]["worst_case"]
    lines = [
        "# Tolerance study", "", STATUS, "",
        f'Project {data["project_id"]} · Revision {data["revision"]} · Study {data["study_id"]}',
        f'Input SHA-256 `{data["input_sha256"]}`', "",
        "## Linear worst case (mm)", "",
        "| Characteristic | Result |","| --- | --- |",
    ]
    labels = {
        "nominal_mm":"Nominal","minimum_mm":"Minimum","maximum_mm":"Maximum",
        "lower_deviation_mm":"Lower deviation","upper_deviation_mm":"Upper deviation",
        "total_variation_mm":"Total variation","lower_margin_mm":"Lower acceptance margin",
        "upper_margin_mm":"Upper acceptance margin","acceptance_margin_mm":"Governing acceptance margin",
        "clearance":"Physical classification","acceptance":"Engineering acceptance",
    }
    lines.extend(f"| {label} | {case[key]} |" for key,label in labels.items())
    acceptance = data["definition"]["acceptance"]
    lines.extend(["", f'Inclusive limits: {acceptance["minimum"]} to {acceptance["maximum"]} mm.', "",
                  "## Ranked physical contributors", "",
                  "| Variable | Signed sensitivity | Range (mm) | Variation share (%) |",
                  "| --- | ---: | ---: | ---: |"])
    for row in data["calculations"]["contributors"]:
        share = row["percent_of_variation"]
        lines.append(f'| {row["variable_id"]} | {row["sensitivity"]} | {row["range_contribution_mm"]} | '
                     f'{"undefined" if share is None else share} |')
    lines.extend(["","## Required outcomes",""])
    lines.extend(f"- {name}: {status}" for name,status in data["required_outcomes"].items())
    lines.extend(["","## Statistical analysis",""])
    for name in ("rss","monte_carlo"):
        findings = data["calculations"][name]
        lines.append(f'**{name.replace("_"," ").upper()}** {findings["status"]}')
        lines.append("")
        for key,value in findings.items():
            if key!="status":
                lines.append(f"- {key}: {escape(str(value))}")
        lines.append("")
    if "statistics" in data["definition"]:
        lines.extend(["## Declared statistical inputs", "", "<pre>",
                      escape(json.dumps(data["definition"]["statistics"],indent=2)), "</pre>", ""])
    lines.extend(["## Limitations","",*(f"- {line}" for line in data["limitations"]), ""])
    return "\n".join(lines)


def inspect_files(path, input_hash, stack, folder, saved):
    sources = source_integrity(stack)
    checks = [sources]
    artifacts = []
    payloads = {}
    for filename in OUTPUTS:
        try:
            raw = local_path(folder/filename).read_bytes()
        except FileNotFoundError:
            checks.append(check("present-"+filename,"NOT_CHECKED",filename,"Reopen mandatory report"))
        except (OSError,ValueError) as error:
            checks.append(check("present-"+filename,"ERROR",str(error),"Safely reopen mandatory report"))
        else:
            artifacts.append({"path":filename,"sha256":digest(raw),"format":filename.rsplit(".",1)[1].upper()})
            payloads[filename] = raw
    if "tolerance-report.json" in payloads:
        try:
            actual = json.loads(payloads["tolerance-report.json"].decode(),object_pairs_hook=unique_pairs,
                                parse_constant=reject_constant)
            calc = actual["calculations"]
            if set(calc)!={"worst_case","contributors","rss","monte_carlo"}:
                raise ValueError("unexpected calculation fields")
            with localcontext() as context:
                context.prec = decimal_precision(stack)
                engine = compute(stack)
                expected = draft_payload(stack,input_hash,engine,sources)
                if set(actual)!=set(expected) or any(actual[k]!=expected[k] for k in expected if k!="calculations"):
                    raise ValueError("report identity, source binding, definition, required outcomes or assumptions differ")
                accept, coefficients = independent_worst_case(stack,calc)
                independent_rss(stack,calc["rss"],coefficients)
                if calc["monte_carlo"]!=engine["monte_carlo"]:
                    raise ValueError("sampling evidence differs from deterministic replay")
        except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError) as error:
            checks.append(check("reopened_calculations","FAIL",str(error),"Independently reconcile report"))
        else:
            checks.append(check("reopened_calculations","PASS",True,"Rational endpoint and variance reconciliation"))
            checks.append(check("worst_case_acceptance",accept,calc["worst_case"],
                                "Test exact independent minimum and maximum against inclusive approved limits"))
            checks.append(check("rss",calc["rss"]["status"],calc["rss"],
                                "Verify explicit assumptions and independent rational variances",
                                stack.spec["required_method"]=="worst_case_and_rss"))
            checks.append(check("monte_carlo",calc["monte_carlo"]["status"],calc["monte_carlo"],
                                "Replay deterministic sampling with recorded parameters",False))
            if "tolerance-report.md" in payloads:
                checks.append(check("markdown_consistency","PASS" if payloads["tolerance-report.md"]==markdown(actual).encode()
                                    else "FAIL",True,"Compare reopened Markdown to the independently reconciled JSON"))
    if saved is not None:
        try:
            earlier = read_json(saved)
            bindings = earlier["input"]["sha256"]==input_hash and earlier["artifacts"]==artifacts and all(
                earlier[key]==expected for key,expected in [
                    ("project_id",stack.spec["project_id"]),("revision",stack.spec["revision"]),
                    ("study_id",stack.spec["study_id"]),("run_id",folder.name)])
        except (ValueError,KeyError,TypeError,AttributeError):
            bindings = False
        checks.append(check("saved_evidence","PASS" if bindings else "FAIL",bindings,
                            "Re-hash exact input and outputs against the saved inspection"))
    return {
        "schema_version":"1.0","project_id":stack.spec["project_id"],"revision":stack.spec["revision"],
        "study_id":stack.spec["study_id"],"run_id":folder.name,"document_status":STATUS,
        "deliverable_type":"tolerance","units":"mm","input":{"path":path.name,"sha256":input_hash},
        "checked_at_utc":datetime.now(timezone.utc).isoformat(),"software":{"python":sys.version.split()[0]},
        "artifacts":artifacts,"results":checks,"overall_result":overall(checks),"limitations":LIMITATIONS,
    }


@dataclass(frozen=True)
class ToleranceResult:
    directory: Path
    report: dict

    @property
    def exit_code(self):
        return {"PASS":0,"FAIL":1,"ERROR":2,"NOT_CHECKED":3}[self.report["overall_result"]]


def generate_tolerance_report(stack_definition, output):
    """Write one isolated draft run, independently reopen it, and return inspection evidence."""
    path,input_hash,stack = load_stack(stack_definition)
    root = local_path(output)
    if not root.is_dir():
        raise ValueError("output must be an existing directory")
    data = draft_payload(stack,input_hash,compute(stack),source_integrity(stack))
    folder = root/uuid4().hex
    folder.mkdir()
    (folder/OUTPUTS[0]).write_bytes(write_json(data))
    (folder/OUTPUTS[1]).write_bytes(markdown(data).encode())
    report = inspect_files(path,input_hash,stack,folder,None)
    try:
        stable = digest(local_path(path).read_bytes())==input_hash
    except (OSError,ValueError):
        stable = False
    if not stable:
        report["results"].append(check("input_stability","ERROR",False,"Re-hash the original input"))
        report["overall_result"] = "ERROR"
    (folder/"inspection.json").write_bytes(write_json(report))
    return ToleranceResult(folder,report)


def inspect_tolerance_result(stack_definition, artifacts):
    """Reinspect a run directory without rewriting the previously saved evidence."""
    path,input_hash,stack = load_stack(stack_definition)
    folder = local_path(artifacts)
    if not folder.is_dir():
        raise ValueError("artifacts must name a tolerance run directory")
    evidence = local_path(folder/"inspection.json")
    saved = evidence.read_bytes() if evidence.exists() else None
    report = inspect_files(path,input_hash,stack,folder,saved)
    if saved is None:
        report["results"].append(check("saved_evidence","NOT_CHECKED",None,"Locate saved exact-byte evidence"))
        report["overall_result"] = overall(report["results"])
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stack",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args(argv)
    try:
        result = generate_tolerance_report(args.stack,args.output)
    except (OSError,ValueError,ArithmeticError) as error:
        print(f"tolerance_analysis: {error}",file=sys.stderr)
        return 2
    print(result.directory)
    return result.exit_code


if __name__=="__main__":
    raise SystemExit(main())
