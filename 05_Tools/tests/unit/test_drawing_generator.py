"""Independent portable acceptance for the C.1 drawing path."""

from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path
import subprocess
import sys
import xml.etree.ElementTree as ET

import cadquery as cq
import ezdxf
import pytest

from cad_core import drawing
from cad_validate import import_step
from drawing_generator import generate_drawing, validate_specification


ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT/"05_Tools/tests/fixtures"
REFERENCE = run_path(str(FIXTURES/"reference_geometry.py"))
NS = {"s": drawing.SVG_NS}


def step_file(path, shape):
    cq.exporters.export(shape, str(path))
    return path


def input_spec():
    return json.loads((FIXTURES/"drawing_plate.json").read_text(encoding="utf-8"))


def write_spec(path, **changes):
    spec = input_spec() | changes
    path.write_text(json.dumps(spec), encoding="utf-8")
    return path


def checks(result):
    return {item["check_id"]:item for item in result.report["results"]}


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    directory = tmp_path_factory.mktemp("c1-plate")
    return step_file(directory/"plate.step", REFERENCE["plate"]())


@pytest.fixture(scope="module")
def standard(plate,tmp_path_factory):
    directory = tmp_path_factory.mktemp("c1-standard")
    result = generate_drawing(plate, FIXTURES/"drawing_plate.json",directory)
    assert result.exit_code == 0, result.report
    return result


def test_imported_independent_step_geometry(plate):
    shape, measured, holes, limitations = drawing.measure(import_step(plate))
    assert shape.isValid() and measured["solid_count"] == 1
    assert measured["volume"] == pytest.approx(46938.141683,abs=1e-6)
    assert measured["surface_area"] == pytest.approx(14947.986693,abs=1e-6)
    assert not limitations
    assert len(holes)==4 and all(h.diameter==pytest.approx(6.5) for h in holes)


def test_reject_step_wire_without_solid(tmp_path):
    path = step_file(tmp_path/"wire.step",cq.Edge.makeLine((0,0,0),(10,0,0)))
    with pytest.raises(ValueError,match="one valid STEP solid"):
        generate_drawing(path,FIXTURES/"drawing_plate.json",tmp_path)


@pytest.mark.parametrize("view,expected", [
    ("front",(7,15)),("top",(7,-10)),("right",(-10,15)),
    ("isometric",(3.5355339059,2.0412414523)),
])
def test_asymmetric_projection(view, expected, tmp_path):
    fixture = step_file(tmp_path/"asymmetric.step",REFERENCE["asymmetric"]())
    shape,_,_,_ = drawing.measure(import_step(fixture))
    strokes,_ = drawing.project(shape,view)
    points = [p for s in strokes if s.layer=="visible" for p in s.points]
    assert any(p==pytest.approx(expected,abs=1e-7) for p in points)
    assert not any(p==pytest.approx((-expected[0],expected[1]),abs=1e-7) for p in points)


@pytest.mark.parametrize("sheet,scale,projection,expected",[
    ("ANSI_B","1:1","first_angle",(431.8,279.4)),
    ("A4","1:2","third_angle",(297,210)),
])
def test_views_align_and_emitted_page_dimensions(plate,tmp_path,sheet,scale,projection,expected):
    requirement = write_spec(tmp_path/"sheet.json", sheet=sheet, scale=scale, projection=projection,formats=["PDF","SVG"])
    result = generate_drawing(plate,requirement,tmp_path)
    assert result.exit_code==0, result.report
    out = checks(result)
    assert out["output-PDF"]["actual"]["page_mm"]==pytest.approx(expected)
    assert out["output-SVG"]["actual"]["page_mm"]==list(expected)
    origins = result.report["layout"]["origins_sheet_mm"]
    front,top,right = (origins[name] for name in ("front","top","right"))
    assert front[0]==top[0] and front[1]==right[1]
    assert (top[1]>front[1])==(projection=="third_angle")
    assert (right[0]>front[0])==(projection=="third_angle")


@pytest.mark.parametrize("scale,length",[("1:10",1),("1:5",2),("1:2",5),("1:1",10),("2:1",20),("5:1",50)])
def test_physical_calibration_segment(scale,length,tmp_path):
    stroke = drawing.transform(drawing.Stroke("visible",((0,0),(10,0))),(14,20),drawing.SCALES[scale])
    sheet = drawing.Sheet(drawing.PAGES["A4"],drawing.SCALES[scale],{},[stroke],
                          [drawing.Label((14,30),drawing.STATUS)])
    path = tmp_path/"calibration.svg"
    drawing.write_svg(path,sheet)
    node = ET.parse(path).find("s:polyline",NS)
    (x0,_),(x1,_) = [tuple(map(float,p.split(","))) for p in node.get("points").split()]
    assert x1-x0==pytest.approx(length,abs=1e-8)
    assert drawing.inspect_svg(path,sheet)["scale_factor"]==length/10
    pdf = tmp_path/"calibration.pdf"
    drawing.write_pdf(pdf,sheet)
    assert drawing.inspect_pdf(pdf,sheet)["vector_paths"]==1


def test_oversize_rejects_without_outputs(plate,tmp_path):
    requirement = write_spec(tmp_path/"oversize.json",scale="5:1")
    with pytest.raises(ValueError,match="does not fit"):
        generate_drawing(plate,requirement,tmp_path)
    assert list(tmp_path.iterdir())==[requirement]


def test_reported_dimensions_and_bore_locations(standard):
    values = checks(standard)
    for axis, length in zip("xyz",(100,60,8)):
        assert values["overall-"+axis]["actual"]==pytest.approx(length)
        assert values["overall-"+axis]["digital_limit_mm"]==.01
    assert values["bores"]["actual"]==pytest.approx([6.5]*4)
    assert values["bore-centers"]["actual"]==[[-40,-20],[-40,20],[40,-20],[40,20]]
    assert values["spacing-x"]["actual"]==pytest.approx(80)
    assert values["spacing-y"]["actual"]==pytest.approx(40)


def test_required_dimension_outside_digital_limit_fails(plate,tmp_path):
    nominal = [{"id":"x","kind":"overall","axis":"x","nominal":100.011,"required":True}]
    result = generate_drawing(plate,write_spec(tmp_path/"fail.json",dimensions=nominal,formats=["SVG"]),tmp_path)
    assert result.exit_code==1
    assert checks(result)["x"]["status"]=="FAIL"
    assert (result.directory/"drawing.svg").is_file()


def test_hidden_bore_segments_have_measured_tangents(plate):
    shape,_,_,_ = drawing.measure(import_step(plate))
    for view,centers in (("front",(-40,40)),("right",(-20,20))):
        hidden = [s.points for s in drawing.project(shape,view)[0]
                  if s.layer=="hidden" and s.radius is None and len(s.points)==2]
        for center in centers:
            for tangent in (center-3.25,center+3.25):
                assert any(a[0]==pytest.approx(tangent) and b[0]==pytest.approx(tangent)
                           and abs(a[1]-b[1])==pytest.approx(8) for a,b in hidden)
        assert all(s.layer=="visible" for s in drawing.project(shape,view,show_hidden=False)[0])


def test_title_notes_center_marks_and_revision(standard):
    root = ET.parse(standard.directory/"drawing.svg").getroot()
    labels = [n.text for n in root.findall("s:text",NS)]
    assert "EXP-001  /  DWG-001  /  REV A" in labels
    assert drawing.STATUS in labels and "NOT FOR MANUFACTURE" in labels
    assert "Reference geometry for review." in labels and "4x DIA 6.5 THRU" in labels
    assert "H1: X -40, Y -20" in labels
    assert {"H1", "H2", "H3", "H4"} <= set(labels)
    assert sum(n.get("data-layer")=="center" for n in root)==12


def test_vector_pdf_inspection(standard):
    actual = checks(standard)["output-PDF"]["actual"]
    assert actual["page_mm"]==pytest.approx((420,297))
    assert actual["circle_envelopes"]==4 and actual["vector_paths"]>40 and actual["labels"]>=16
    pdf = (standard.directory/"drawing.pdf").read_bytes()
    assert b"(4x DIA 6.5 THRU) Tj" in pdf and b"/Subtype /Image" not in pdf


def test_header_only_pdf_is_not_checked(tmp_path):
    path = tmp_path/"invalid.pdf"
    path.write_bytes(b"%PDF-1.4\n%%EOF\n")
    sheet = drawing.Sheet(drawing.PAGES["A4"],1,{},[],[])
    with pytest.raises(drawing.UnsupportedOutput):
        drawing.inspect_pdf(path,sheet)


def test_svg_profile_is_physical_inert_and_exact(standard):
    actual = checks(standard)["output-SVG"]["actual"]
    assert actual["page_mm"]==[420,297] and actual["scale_factor"]==1
    root = ET.parse(standard.directory/"drawing.svg").getroot()
    assert root.attrib=={"width":"420mm","height":"297mm","viewBox":"0 0 420 297"}
    circles = root.findall("s:circle",NS)
    assert len(circles)==4 and all(float(item.get("r"))==pytest.approx(3.25) for item in circles)


@pytest.mark.parametrize("payload",['<script/>','<image href="https://example.invalid/x"/>',
                                    '<text x="14" y="190" font-size="8" font-family="sans-serif" onclick="x"/>'])
def test_svg_rejects_executable_or_external_content(tmp_path,payload):
    path = tmp_path/"unsafe.svg"
    path.write_text(f'<svg xmlns="{drawing.SVG_NS}" width="297mm" height="210mm" viewBox="0 0 297 210">{payload}</svg>')
    sheet = drawing.Sheet(drawing.PAGES["A4"],1,{},[],[])
    with pytest.raises(ValueError,match="unsupported, executable or external"):
        drawing.inspect_svg(path,sheet)


def test_svg_rejects_external_stylesheet_instruction(tmp_path):
    path = tmp_path/"stylesheet.svg"
    path.write_text('<?xml-stylesheet href="https://example.invalid/x.css"?>'
                    f'<svg xmlns="{drawing.SVG_NS}" width="297mm" height="210mm" viewBox="0 0 297 210"/>')
    sheet = drawing.Sheet(drawing.PAGES["A4"],1,{},[],[])
    with pytest.raises(ValueError,match="unsupported SVG declaration"):
        drawing.inspect_svg(path,sheet)


def test_pdf_rejects_unverified_clip(tmp_path):
    sheet = drawing.Sheet(drawing.PAGES["A4"],1,{},[drawing.Stroke("visible",((20,20),(30,20)))],[])
    path = tmp_path/"clipped.pdf"
    drawing.write_pdf(path,sheet)
    data = path.read_bytes()
    changed = data.replace(b"0 0 841.8897637795 595.2755905512 re W n",
                           b"0 0 841.8897637795 095.2755905512 re W n",1)
    assert changed!=data
    path.write_bytes(changed)
    with pytest.raises(drawing.UnsupportedOutput,match="clipping"):
        drawing.inspect_pdf(path,sheet)


def test_dxf_round_trip_at_1_to_1(standard):
    output = checks(standard)["output-DXF"]["actual"]
    assert output["envelope_mm"]==[100,60] and output["units"]=="mm"
    assert output["entity_count"]==8 and output["audit_errors"]==0
    doc = ezdxf.readfile(standard.directory/"drawing.dxf")
    assert doc.units==ezdxf.units.MM
    circles = list(doc.modelspace().query('CIRCLE[layer=="PROFILE"]'))
    assert sorted((c.dxf.center.x,c.dxf.center.y,c.dxf.radius*2) for c in circles)==[
        (-40,-20,6.5),(-40,20,6.5),(40,-20,6.5),(40,20,6.5)]
    assert drawing.STATUS in doc.modelspace().query('TEXT[layer=="DRAFT_NOTICE"]')[0].dxf.text


def test_unknown_required_characteristic_stays_not_checked(plate,tmp_path):
    spec = write_spec(tmp_path/"curve.json",required_checks=["general_curve_equivalence"],formats=["SVG"])
    result = generate_drawing(plate,spec,tmp_path)
    assert result.exit_code==3
    assert checks(result)["general_curve_equivalence"]["status"]=="NOT_CHECKED"


def test_nonrectangular_dxf_does_not_emit_profile(tmp_path):
    model = cq.Workplane("XY").polyline([(0,0),(40,0),(0,30)]).close().extrude(4)
    path = step_file(tmp_path/"triangle.step",model)
    spec = write_spec(tmp_path/"dxf.json",dimensions=[],formats=["DXF"])
    result = generate_drawing(path,spec,tmp_path)
    assert result.exit_code==3
    assert not (result.directory/"drawing.dxf").exists()


@pytest.mark.parametrize("change",[
    {"schema_version":"2.0"},{"formats":["PDF","PDF"]},{"scale":"3:1"},
    {"dimensions":[{"id":"bad","kind":"overall","axis":"x","nominal":float("inf"),"required":True}]},
    {"title_block":{"title":"Invalid\nnew line","sheet_number":1,"sheet_count":1}},
])
def test_spec_rejects_invalid_inputs(change):
    with pytest.raises(ValueError):
        validate_specification(input_spec() | change)


def test_path_traversal_is_rejected(plate,tmp_path):
    with pytest.raises(ValueError,match="unsafe"):
        generate_drawing(plate,FIXTURES/"drawing_plate.json",tmp_path/"..")


def test_exact_byte_traceability(plate,standard):
    report = standard.report
    assert report["model"]["sha256"]==sha256(plate.read_bytes()).hexdigest()
    assert report["requirements"]["sha256"]==sha256((FIXTURES/"drawing_plate.json").read_bytes()).hexdigest()
    assert report["run_id"]==standard.directory.name
    stored = json.loads((standard.directory/"inspection.json").read_text())
    assert stored["project_id"]=="EXP-001" and stored["revision"]=="A" and stored["overall_result"]=="PASS"
    for item in stored["artifacts"]:
        assert sha256((standard.directory/item["path"]).read_bytes()).hexdigest()==item["sha256"]


def test_headless_cli_and_protected_project_files(plate,tmp_path):
    project = ROOT/"02_Experiments/EXP-001_Mounting_Plate"
    def recorded_files():
        return {p.relative_to(project):sha256(p.read_bytes()).hexdigest()
                for p in project.rglob("*") if p.is_file()}
    before = recorded_files()
    spec = write_spec(tmp_path/"headless.json",formats=["PDF","SVG","DXF"])
    script = """
import runpy
import sys
class Guard:
    def find_spec(self, name, *args):
        if name.startswith(('ocp_vscode', 'ocp_viewer_core', 'tkinter', 'PySide', 'PyQt')):
            raise AssertionError(name)
def no_network(event, args):
    if event in {'socket.connect', 'socket.getaddrinfo'}:
        raise AssertionError(event)
sys.meta_path.insert(0, Guard())
sys.addaudithook(no_network)
sys.path.insert(0, str(__import__('pathlib').Path(sys.argv[1]).parent))
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""
    result = subprocess.run([sys.executable,"-B","-c",script,str(ROOT/"05_Tools/drawing_generator.py"),
                             "--model",str(plate),"--requirements",str(spec),"--output",str(tmp_path)],
                            capture_output=True,text=True,timeout=45)
    assert result.returncode==0,result.stdout+result.stderr
    assert json.loads((Path(result.stdout.strip())/"inspection.json").read_text())["overall_result"]=="PASS"
    assert recorded_files()==before
