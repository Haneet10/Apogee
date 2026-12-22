"""OpenRocket import: .ork designs translated into Apogee's rocket model."""

import gzip
import io
import math
import zipfile

import pytest
import yaml

from apogee.aero import Aerodynamics
from apogee.cli import example_path, main
from apogee.openrocket import OrkFileError, ork_from_xml, read_ork
from apogee.rocket import load_rocket, rocket_from_dict


@pytest.fixture(scope="module")
def pair():
    """Kestrel from the YAML file and from its OpenRocket twin."""
    return load_rocket(example_path("rocket.yaml")), read_ork(example_path("kestrel.ork")).rocket()


# --- Kestrel: the same rocket either way ----------------------------------------


def test_kestrel_ork_is_the_yaml_rocket(pair):
    yaml_rocket, ork_rocket = pair
    assert ork_rocket.name == "Kestrel"
    assert ork_rocket.length == pytest.approx(yaml_rocket.length, abs=1e-9)
    assert len(ork_rocket.parts) == len(yaml_rocket.parts)
    for t in (0.0, 2.0, 10.0):
        a, b = yaml_rocket.mass_properties(t), ork_rocket.mass_properties(t)
        assert b.mass == pytest.approx(a.mass, rel=1e-9)
        assert b.cg == pytest.approx(a.cg, abs=1e-9)
    assert ork_rocket.motor_position == pytest.approx(yaml_rocket.motor_position, abs=1e-9)
    assert ork_rocket.finish == yaml_rocket.finish
    assert {p.component.name for p in ork_rocket.parts} >= {"Motor mount", "Fins", "Avionics bay"}


def test_kestrel_ork_has_the_same_aerodynamics(pair):
    yaml_rocket, ork_rocket = pair
    a, b = Aerodynamics(yaml_rocket), Aerodynamics(ork_rocket)
    for mach in (0.3, 0.9, 1.5):
        assert b.center_of_pressure(mach) == pytest.approx(a.center_of_pressure(mach), abs=1e-9)
        assert b.cn_alpha(mach) == pytest.approx(a.cn_alpha(mach), rel=1e-9)


def test_kestrel_import_is_clean_and_round_trips_through_yaml():
    imported = read_ork(example_path("kestrel.ork"))
    assert imported.notes == []
    assert imported.design["motor"] == {"name": "Cesaroni M1670", "overhang": "15mm"}
    nose = imported.design["components"][0]["nose_cone"]
    assert nose["shape"] == "von_karman" and nose["mass"] == "880g"
    again = rocket_from_dict(yaml.safe_load(imported.yaml()))
    assert again.mass_properties(0).mass == pytest.approx(imported.rocket().mass_properties(0).mass)


def test_zipped_and_gzipped_files_read_the_same(tmp_path):
    xml = example_path("kestrel.ork").read_bytes()
    zipped = tmp_path / "zipped.ork"
    with zipfile.ZipFile(zipped, "w") as z:
        z.writestr("rocket.ork", xml)
        z.writestr("thumbnail.png", b"\x89PNG")
    gz = tmp_path / "old.ork"
    gz.write_bytes(gzip.compress(xml))
    plain = read_ork(example_path("kestrel.ork")).design
    assert read_ork(zipped).design == plain
    assert read_ork(gz).design == plain


# --- Building designs part by part ------------------------------------------------

NOSE = """<nosecone><name>Nose</name><finish>normal</finish>
  <material type="bulk" density="1250.0">PLA</material>
  <length>0.2</length><thickness>0.002</thickness><shape>ogive</shape>
  <shapeparameter>1.0</shapeparameter><aftradius>auto 0.03</aftradius>{extra}</nosecone>"""

FINS = """<trapezoidfinset><name>Fins</name><fincount>4</fincount>
  <axialoffset method="bottom">0.0</axialoffset>
  <material type="bulk" density="630.0">Plywood (birch)</material>
  <thickness>0.003</thickness><rootchord>0.1</rootchord><tipchord>0.04</tipchord>
  <sweeplength>0.05</sweeplength><height>0.06</height></trapezoidfinset>"""


def tube(contents: str = "", length: float = 0.6, name: str = "Body") -> str:
    return f"""<bodytube><name>{name}</name><finish>normal</finish>
      <material type="bulk" density="680.0">Cardboard</material>
      <length>{length}</length><thickness>0.0015</thickness><radius>auto 0.03</radius>
      <subcomponents>{contents}</subcomponents></bodytube>"""


def design(*parts: str, nose_extra: str = "", stage_extra: str = "", stages: int = 1) -> str:
    stage = f"""<stage><name>Sustainer</name>{stage_extra}<subcomponents>
      {NOSE.format(extra=nose_extra)}{"".join(parts)}</subcomponents></stage>"""
    return f"""<openrocket version="1.9" creator="OpenRocket test">
      <rocket><name>Test</name><subcomponents>{stage * stages}</subcomponents></rocket>
    </openrocket>"""


def contents(imported, index: int = 1) -> list:
    return imported.design["components"][index]["body_tube"].get("contents", [])


def test_positions_from_top_bottom_middle_and_absolute():
    rings = "".join(
        f"""<bulkhead><name>{name}</name><axialoffset method="{m}">{v}</axialoffset>
        <material type="bulk" density="630.0">Plywood (birch)</material>
        <length>0.01</length><outerradius>auto</outerradius></bulkhead>"""
        for name, m, v in (
            ("top", "top", 0.1),
            ("bottom", "bottom", -0.1),
            ("middle", "middle", 0.05),
            ("absolute", "absolute", 0.5),
        )
    )
    imported = ork_from_xml(design(tube(rings)))
    where = {
        spec["name"]: spec["position"] for item in contents(imported) for spec in item.values()
    }
    # tube starts 0.2 m from the tip and is 0.6 m long
    assert where == {"top": "100mm", "bottom": "490mm", "middle": "345mm", "absolute": "300mm"}
    rocket = imported.rocket()
    assert {p.component.name: round(p.position, 6) for p in rocket.parts}["absolute"] == 0.5


def test_rings_fit_the_motor_mount_and_engine_blocks_fill_it():
    mount = """<innertube><name>Mount</name><axialoffset method="bottom">0</axialoffset>
      <material type="bulk" density="680.0">Cardboard</material><length>0.3</length>
      <outerradius>0.0145</outerradius><thickness>0.001</thickness>
      <motormount><overhang>0.01</overhang><motor configid="a">
      <manufacturer>Cesaroni Technology</manufacturer><designation>M1670</designation>
      </motor></motormount>
      <subcomponents><engineblock><name>Block</name><axialoffset method="top">0</axialoffset>
        <material type="bulk" density="680.0">Cardboard</material><length>0.005</length>
        <outerradius>auto</outerradius><thickness>0.004</thickness></engineblock></subcomponents>
      </innertube>"""
    ring = """<centeringring><name>Ring</name><instancecount>2</instancecount>
      <instanceseparation>0.1</instanceseparation><axialoffset method="top">0.35</axialoffset>
      <material type="bulk" density="630.0">Plywood (birch)</material><length>0.005</length>
      <outerradius>auto</outerradius><innerradius>auto</innerradius></centeringring>"""
    imported = ork_from_xml(design(tube(mount + ring)))
    specs = [spec for item in contents(imported) for spec in item.values()]
    rings = [s for s in specs if s["name"] == "Ring"]
    assert [r["position"] for r in rings] == ["350mm", "450mm"]
    assert all(r["inner_diameter"] == "29mm" and "diameter" not in r for r in rings)
    block = next(s for s in specs if s["name"] == "Block")
    assert block["diameter"] == "27mm" and block["inner_diameter"] == "19mm"
    assert imported.design["motor"] == {"name": "Cesaroni M1670", "overhang": "10mm"}


def test_parachute_mass_from_canopy_and_lines_and_its_deployment():
    chutes = """<parachute><name>Main</name><axialoffset method="top">0.05</axialoffset>
      <packedlength>0.05</packedlength><packedradius>auto 0.0285</packedradius><cd>auto</cd>
      <material type="surface" density="0.067">Ripstop nylon</material>
      <deployevent>altitude</deployevent><deployaltitude>250.0</deployaltitude>
      <diameter>0.9</diameter><linecount>8</linecount><linelength>0.9</linelength>
      <linematerial type="line" density="0.002">Cord</linematerial></parachute>
      <parachute><name>Spare</name><axialoffset method="top">0.2</axialoffset>
      <packedlength>0.03</packedlength><cd>1.0</cd><overridemass>0.05</overridemass>
      <material type="surface" density="0.067">Ripstop nylon</material>
      <deployevent>never</deployevent><diameter>0.3</diameter></parachute>
      <parachute><name>Ejection</name><axialoffset method="top">0.3</axialoffset>
      <packedlength>0.03</packedlength><cd>1.2</cd><overridemass>0.04</overridemass>
      <deployevent>ejection</deployevent><diameter>0.4</diameter></parachute>"""
    imported = ork_from_xml(design(tube(chutes)))
    specs = {spec["name"]: spec for item in contents(imported) for spec in item.values()}
    main_chute = specs["Main"]
    canopy = math.pi * 0.9**2 / 4 * 0.067
    lines = 8 * 0.9 * 0.002
    assert float(main_chute["mass"].removesuffix("g")) == pytest.approx(
        1000 * (canopy + lines), abs=0.01
    )
    assert main_chute["deploy"] == "250m" and main_chute["cd"] == 0.8
    assert "Spare" not in specs
    assert specs["Ejection"]["deploy"] == "apogee"
    assert any("never to deploy" in n for n in imported.notes)
    assert any("'ejection'" in n for n in imported.notes)


def test_elliptical_and_freeform_fins_keep_root_span_and_area():
    ell = FINS.replace("trapezoidfinset", "ellipticalfinset")
    free = """<freeformfinset><name>Free</name><fincount>3</fincount>
      <axialoffset method="bottom">0.0</axialoffset>
      <material type="bulk" density="630.0">Plywood (birch)</material><thickness>0.003</thickness>
      <finpoints><point x="0" y="0"/><point x="0.06" y="0.05"/><point x="0.1" y="0.05"/>
      <point x="0.12" y="0"/></finpoints></freeformfinset>"""
    for part, area in ((ell, math.pi / 4 * 0.1 * 0.06), (free, 0.5 * (0.12 + 0.04) * 0.05)):
        imported = ork_from_xml(design(tube(part)))
        fins = next(item["fins"] for item in contents(imported) if "fins" in item)
        mm = {
            k: float(v.removesuffix("mm")) / 1000 for k, v in fins.items() if str(v).endswith("mm")
        }
        assert 0.5 * (mm["root_chord"] + mm["tip_chord"]) * mm["span"] == pytest.approx(
            area, rel=1e-3
        )
        assert any("same root, span and area" in n for n in imported.notes)
        imported.rocket()


def test_a_coupler_across_a_joint_keeps_its_mass_at_its_cg():
    coupler = """<tubecoupler><name>Coupler</name><axialoffset method="bottom">0.05</axialoffset>
      <material type="bulk" density="1850.0">Fiberglass</material><length>0.1</length>
      <outerradius>auto</outerradius><thickness>0.002</thickness></tubecoupler>"""
    imported = ork_from_xml(design(tube(coupler, 0.4, "Front"), tube("", 0.4, "Rear")))
    rocket = imported.rocket()
    part = next(p for p in rocket.parts if p.component.name == "Coupler")
    outer = 0.03 - 0.0015
    expected = math.pi * (outer**2 - (outer - 0.002) ** 2) * 0.1 * 1850.0
    assert part.mass_properties().mass == pytest.approx(expected, rel=1e-3)
    # front 0.2-0.6 m, coupler spans 0.55-0.65 m: CG on the joint, kept in the tube holding it
    assert part.mass_properties().cg == pytest.approx(0.6, abs=1e-4)
    assert any("across a tube joint" in n for n in imported.notes)


def test_nose_shoulder_becomes_a_tube_in_the_first_body_tube():
    extra = """<aftshoulderradius>0.0285</aftshoulderradius>
      <aftshoulderlength>0.05</aftshoulderlength><aftshoulderthickness>0.0015</aftshoulderthickness><aftshouldercapped>true</aftshouldercapped>"""
    imported = ork_from_xml(design(tube(), nose_extra=extra))
    names = [spec["name"] for item in contents(imported) for spec in item.values()]
    assert names == ["Nose shoulder", "Nose shoulder cap"]
    shoulder = contents(imported)[0]["inner_tube"]
    assert shoulder["position"] == "0mm" and shoulder["length"] == "50mm"


def test_a_whole_stage_mass_override_becomes_ballast_at_its_cg():
    plain = ork_from_xml(design(tube(FINS))).rocket()
    base = plain.dry_mass_properties()
    target = base.mass + 0.25
    stage_extra = (
        f"<overridemass>{target}</overridemass>"
        "<overridesubcomponentsmass>true</overridesubcomponentsmass>"
    )
    imported = ork_from_xml(design(tube(FINS), stage_extra=stage_extra))
    heavy = imported.rocket().dry_mass_properties()
    assert heavy.mass == pytest.approx(target, abs=1e-5)
    assert heavy.cg == pytest.approx(base.cg, abs=1e-4)
    assert any("ballast" in n for n in imported.notes)


def test_a_motor_tube_sticking_out_of_the_tail_is_trimmed():
    mount = """<innertube><name>Mount</name><axialoffset method="bottom">0.006</axialoffset>
      <material type="bulk" density="680.0">Cardboard</material><length>0.3</length>
      <outerradius>0.0145</outerradius><thickness>0.001</thickness>
      <motormount><overhang>0.01</overhang><motor configid="a"><manufacturer>CTI</manufacturer>
      <designation>M1670</designation></motor></motormount></innertube>"""
    imported = ork_from_xml(design(tube(mount)))
    spec = contents(imported)[0]["inner_tube"]
    assert spec["length"] == "294mm" and spec["motor_mount"] is True
    assert imported.design["motor"]["overhang"] == "16mm"


def test_skipped_parts_and_unknown_motors_are_reported():
    lug = """<launchlug><name>Lug</name><axialoffset method="middle">0</axialoffset>
      <material type="bulk" density="680.0">Cardboard</material><radius>0.003</radius>
      <length>0.03</length><thickness>0.001</thickness></launchlug>"""
    mount = """<innertube><name>Mount</name><axialoffset method="bottom">0</axialoffset>
      <material type="bulk" density="680.0">Cardboard</material><length>0.1</length>
      <outerradius>0.0095</outerradius><thickness>0.0005</thickness>
      <motormount><motor configid="a"><manufacturer>Estes</manufacturer>
      <designation>C6</designation></motor></motormount></innertube>"""
    imported = ork_from_xml(design(tube(lug + mount + FINS)))
    assert any("Lug left out" in n for n in imported.notes)
    assert any("Estes C6 is not in Apogee's catalogue" in n for n in imported.notes)
    assert "motor" not in imported.design
    rocket = imported.rocket()
    assert any("Lug left out" in w for w in rocket.warnings)


@pytest.mark.parametrize(
    ("xml", "message"),
    [
        (design(tube(), stages=2), "2 stages"),
        (design("<transition><name>Boattail</name></transition>"), "transition"),
        (design(tube(FINS.replace("<fincount>4", "<fincount>1"))), "1 fin"),
        ("<rocket/>", "not an OpenRocket design"),
        ("not xml", "bad XML"),
        (design(), "no body tube"),
    ],
)
def test_designs_apogee_cannot_fly_are_refused(xml, message):
    with pytest.raises(OrkFileError, match=message):
        ork_from_xml(xml, "x.ork")


def test_damaged_archives_are_reported(tmp_path):
    bad = tmp_path / "bad.ork"
    bad.write_bytes(b"PK\x03\x04 broken")
    with pytest.raises(OrkFileError, match="zip"):
        read_ork(bad)
    empty = tmp_path / "empty.ork"
    with zipfile.ZipFile(empty, "w") as z:
        z.writestr("readme.txt", "nothing here")
    with pytest.raises(OrkFileError, match=r"no rocket\.ork"):
        read_ork(empty)
    with pytest.raises(FileNotFoundError):
        read_ork(tmp_path / "missing.ork")


# --- Command line ---------------------------------------------------------------


def test_cli_import_writes_a_rocket_file(tmp_path):
    out = io.StringIO()
    target = tmp_path / "kestrel.yaml"
    code = main(["import", str(example_path("kestrel.ork")), "-o", str(target)], out=out)
    text = out.getvalue()
    assert code == 0, text
    assert "Static margin" in text and "2.31" in text
    assert f"Wrote {target}" in text
    assert load_rocket(target).mass_properties(0).mass == pytest.approx(
        load_rocket(example_path("rocket.yaml")).mass_properties(0).mass
    )


def test_cli_reads_ork_files_everywhere():
    out = io.StringIO()
    assert main(["rocket", str(example_path("kestrel.ork"))], out=out) == 0
    assert "Kestrel" in out.getvalue()


def test_cli_import_explains_a_bad_file(tmp_path, capsys):
    bad = tmp_path / "x.ork"
    bad.write_text("<openrocket/>")
    assert main(["import", str(bad)], out=io.StringIO()) != 0
    assert "not an OpenRocket design" in capsys.readouterr().err


# --- Found by the OpenRocket cross-check -------------------------------------------


def test_an_automatic_tube_radius_matches_the_nose_not_the_stale_number():
    # OpenRocket writes `auto <last shown value>`; the number can be stale. The
    # tube's real radius is the nose's (and an automatic nose matches the tube).
    nose_fixed = design(tube()).replace(
        "<aftradius>auto 0.03</aftradius>", "<aftradius>0.0125</aftradius>"
    )
    imported = ork_from_xml(nose_fixed)
    assert imported.design["components"][1]["body_tube"]["diameter"] == "25mm"
    tube_fixed = design(tube()).replace("<radius>auto 0.03</radius>", "<radius>0.02</radius>")
    imported = ork_from_xml(tube_fixed)
    assert imported.design["components"][0]["nose_cone"]["diameter"] == "40mm"


def test_fin_cross_section_carries_over():
    for edges, expected in (("square", "square"), ("airfoil", "airfoil"), ("rounded", None)):
        fins = FINS.replace("</height>", f"</height><crosssection>{edges}</crosssection>")
        spec = next(c["fins"] for c in contents(ork_from_xml(design(tube(fins)))) if "fins" in c)
        assert spec.get("cross_section") == expected


def test_a_motor_saved_beside_the_design_is_used(tmp_path):
    rse = """<engine-database><engine-list><engine code="Q1670" mfg="Imaginary" dia="24"
      len="300" initWt="900" propWt="500" delays="0"><data><eng-data t="0.1" f="1600"/>
      <eng-data t="1.5" f="1700"/><eng-data t="1.6" f="0"/></data></engine></engine-list>
      </engine-database>"""
    mount = """<innertube><name>Mount</name><axialoffset method="bottom">0</axialoffset>
      <material type="bulk" density="680.0">Cardboard</material><length>0.3</length>
      <outerradius>0.0145</outerradius><thickness>0.001</thickness>
      <motormount><motor configid="a"><manufacturer>Imaginary</manufacturer>
      <designation>Q1670</designation></motor></motormount></innertube>"""
    (tmp_path / "designs").mkdir()
    ork = tmp_path / "designs" / "test.ork"
    ork.write_text(design(tube(mount + FINS)))
    assert "motor" not in read_ork(ork).design  # not in the catalogue
    (tmp_path / "designs" / "Q1670.rse").write_text(rse)
    imported = read_ork(ork)
    assert imported.design["motor"] == {"file": "Q1670.rse", "designation": "Q1670"}
    assert imported.rocket().motor.designation == "Q1670"
    # the YAML written elsewhere points back at the curve
    out = tmp_path / "out"
    out.mkdir()
    text = imported.yaml(out)
    assert "file: ../designs/Q1670.rse" in text
    (out / "test.yaml").write_text(text)
    assert load_rocket(out / "test.yaml").motor.designation == "Q1670"
