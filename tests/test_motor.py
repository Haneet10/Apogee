import math
from pathlib import Path

import numpy as np
import pytest

from apogee.motor import MotorFileError, impulse_class, load_motor, parse_eng

EXAMPLE = Path(__file__).parents[1] / "examples" / "motors" / "Cesaroni_M1670.eng"

# A hand-checkable motor: 0.1 s ramp to 10 N, 0.8 s flat, 0.1 s ramp down.
TRAPEZOID = """; comment line
C10-0 24 70 3-5-P 0.010 0.025 TST
0.1 10   ; inline comment
0.9 10
1.0 0
"""


def test_header_fields_are_read_in_si():
    (m,) = parse_eng(TRAPEZOID)
    assert m.designation == "C10-0"
    assert m.manufacturer == "TST"
    assert m.diameter == pytest.approx(0.024)
    assert m.length == pytest.approx(0.070)
    assert m.delays == (3.0, 5.0)
    assert m.propellant_mass == 0.010
    assert m.case_mass == pytest.approx(0.015)


def test_implicit_zero_start_and_trapezoid_impulse():
    (m,) = parse_eng(TRAPEZOID)
    assert m.time[0] == 0.0 and m.thrust[0] == 0.0
    # 0.5·0.1·10 + 0.8·10 + 0.5·0.1·10 = 9 N·s
    assert m.total_impulse == pytest.approx(9.0)
    assert m.average_thrust == pytest.approx(9.0)
    assert m.peak_thrust == 10.0
    assert m.impulse_class == "C"
    assert m.impulse_check() is None
    assert m.warnings == ()


def test_impulse_at_is_exact_on_piecewise_linear_thrust():
    (m,) = parse_eng(TRAPEZOID)
    assert m.impulse_at(0.05) == pytest.approx(0.5 * 0.05 * 5.0)  # area of ramp triangle
    assert m.impulse_at(0.5) == pytest.approx(0.5 + 4.0)
    assert m.impulse_at(-1.0) == 0.0
    assert m.impulse_at(2.0) == pytest.approx(9.0)
    t = np.linspace(0.0, 1.0, 20001)
    f = np.array([m.thrust_at(x) for x in t])
    numeric = np.sum(0.5 * (f[1:] + f[:-1]) * np.diff(t))
    assert numeric == pytest.approx(m.total_impulse, rel=1e-6)


def test_thrust_is_zero_outside_the_burn_and_linear_inside():
    (m,) = parse_eng(TRAPEZOID)
    # The simulator asks for thrust on the rail before t = 0 and all through
    # the coast, so both ends must read zero rather than the end values.
    assert m.thrust_at(-0.5) == 0.0
    assert m.thrust_at(m.burn_time) == 0.0
    assert m.thrust_at(m.burn_time + 10.0) == 0.0
    assert m.thrust_at(0.05) == pytest.approx(5.0)
    assert m.thrust_at(0.95) == pytest.approx(5.0)


def test_specific_impulse_by_hand():
    (m,) = parse_eng(TRAPEZOID)
    # 9 N·s from 10 g of propellant: 9 / (0.010 · 9.80665) = 91.77 s
    assert m.specific_impulse == pytest.approx(9.0 / (0.010 * 9.80665))
    assert m.specific_impulse == pytest.approx(91.77, abs=0.01)


def test_mass_falls_with_delivered_impulse():
    (m,) = parse_eng(TRAPEZOID)
    assert m.mass_at(0.0) == pytest.approx(0.025)
    assert m.mass_at(0.5) == pytest.approx(0.015 + 0.010 * (1 - 4.5 / 9.0))
    assert m.mass_at(5.0) == pytest.approx(0.015)


def test_inertia_matches_tube_plus_cylinder():
    (m,) = parse_eng(TRAPEZOID)
    r, length = 0.012, 0.070
    ixx, iyy = m.inertia_at(0.0)
    assert ixx == pytest.approx(0.015 * r**2 + 0.5 * 0.010 * r**2)
    assert iyy == pytest.approx(
        0.015 * (6 * r**2 + length**2) / 12 + 0.010 * (3 * r**2 + length**2) / 12
    )
    ixx_b, _ = m.inertia_at(10.0)
    assert ixx_b == pytest.approx(0.015 * r**2)


@pytest.mark.parametrize(
    ("impulse", "letter"),
    [
        (0.3, "1/8A"),
        (0.5, "1/4A"),
        (1.0, "1/2A"),
        (2.5, "A"),
        (2.51, "B"),
        (10.0, "C"),
        (40.0, "E"),
        (640.0, "I"),
        (6026.0, "M"),
        (40960.0, "O"),
    ],
)
def test_impulse_classes(impulse, letter):
    assert impulse_class(impulse) == letter


@pytest.mark.parametrize("impulse", [0.0, -5.0, math.nan, math.inf])
def test_impulse_class_rejects_non_physical_impulse(impulse):
    with pytest.raises(ValueError, match="finite positive"):
        impulse_class(impulse)


def test_example_motor_matches_its_published_impulse():
    m = load_motor(EXAMPLE)
    assert m.designation == "M1670-BS"
    # Cesaroni lists 6,026 N·s for the M1670; the curve should integrate to it.
    assert m.total_impulse == pytest.approx(6026.0, rel=1e-3)
    assert m.impulse_class == "M"
    assert m.warnings == ()
    assert m.burn_time == pytest.approx(3.9)


def test_wrong_class_is_flagged_but_still_loads():
    (m,) = parse_eng(TRAPEZOID.replace("C10-0", "F10-0"))
    assert "class C, not F" in m.warnings[0]


def test_missing_final_zero_is_added_with_warning():
    (m,) = parse_eng("A8 18 70 0 0.003 0.016 X\n0.1 8\n0.4 8\n")
    assert m.thrust[-1] == 0.0
    assert "did not end at zero" in m.warnings[0]


def test_several_motors_in_one_file(tmp_path):
    text = TRAPEZOID + "\n" + TRAPEZOID.replace("C10-0", "C11-0")
    path = tmp_path / "two.eng"
    path.write_text(text)
    assert len(parse_eng(text)) == 2
    assert load_motor(path, "c11").designation == "C11-0"
    with pytest.raises(MotorFileError, match="several motors"):
        load_motor(path)
    with pytest.raises(MotorFileError, match="it has: C10-0, C11-0"):
        load_motor(path, "D12")


def test_designations_starting_with_a_digit():
    (m,) = parse_eng("1/2A6 18 70 2 0.0016 0.015 X\n0.05 6\n0.2 4\n0.3 0\n")
    assert m.designation_class == "1/2A"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "no motor found"),
        ("C6 18 70 0 0.01\n0.1 5\n", "needs 7 fields"),
        ("C6 18 70 0 0.03 0.02 X\n0.1 5\n0.2 0\n", "may be swapped"),
        ("C6 18 70 0 0.01 0.02 X\n0.2 5\n0.1 0\n", "line 3: time 0.1 s is not after"),
        ("C6 18 70 0 0.01 0.02 X\n0.1 -5\n", "cannot be negative"),
        ("C6 18 70 0 0.01 0.02 X\n0.1 five\n", "line 2: expected 'time thrust'"),
        ("C6 18 70 0 0.01 0.02 X\n", "no thrust data"),
        ("C6 18 70 0 0.01 0.02 X\n0.1 nan\n0.2 0\n", "line 2: time and thrust must be finite"),
        ("C6 18 70 0 0.01 0.02 X\n0.1 inf\n0.2 0\n", "must be finite"),
        ("C6 18 70 0 0.01 0.02 X\n-0.1 5\n0.2 0\n", "line 2: time cannot be negative"),
        ("C6 18 70 0 0.01 0.02 X\n0.1 0\n0.2 0\n", "zero thrust at every point"),
        ("C6 nan 70 0 0.01 0.02 X\n0.1 5\n0.2 0\n", "line 1: diameter, length and masses"),
        ("C6 18 inf 0 0.01 0.02 X\n0.1 5\n0.2 0\n", "positive, finite"),
        ("C6 18 70 0 0.01 nan X\n0.1 5\n0.2 0\n", "positive, finite"),
    ],
)
def test_malformed_files_say_what_is_wrong(text, message):
    with pytest.raises(MotorFileError, match=message):
        parse_eng(text)


def test_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError, match="motor file not found"):
        load_motor(tmp_path / "nope.eng")


# --- RockSim .rse ----------------------------------------------------------------

M1670_RSE = """<engine-database>
  <engine-list>
    <engine code="M1670" mfg="Cesaroni" dia="75." len="757." initWt="5231."
            propWt="3101." delays="0" Itot="6026.">
      <comments>Same points as examples/motors/Cesaroni_M1670.eng</comments>
      <data>
{rows}
      </data>
    </engine>
  </engine-list>
</engine-database>
"""


def m1670_rse() -> str:
    eng = load_motor(EXAMPLE)
    rows = "\n".join(
        f'        <eng-data t="{t}" f="{f}" m="0" cg="378"/>'
        for t, f in zip(eng.time, eng.thrust, strict=True)
    )
    return M1670_RSE.format(rows=rows)


def test_rse_and_eng_copies_of_a_motor_fly_the_same(tmp_path):
    from apogee.motor import parse_rse

    eng = load_motor(EXAMPLE)
    (rse,) = parse_rse(m1670_rse())
    assert rse.designation == "M1670" and rse.manufacturer == "Cesaroni"
    assert rse.diameter == pytest.approx(eng.diameter)
    assert rse.length == pytest.approx(eng.length)
    assert rse.loaded_mass == pytest.approx(eng.loaded_mass)
    assert rse.propellant_mass == pytest.approx(eng.propellant_mass)
    assert rse.total_impulse == pytest.approx(eng.total_impulse)
    for t in (0.05, 1.0, 3.35):
        assert rse.thrust_at(t) == pytest.approx(eng.thrust_at(t))
        assert rse.mass_at(t) == pytest.approx(eng.mass_at(t))
    path = tmp_path / "M1670.rse"
    path.write_text(m1670_rse())
    assert load_motor(path).total_impulse == pytest.approx(eng.total_impulse)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("<engine-database/>", "no motor found"),
        ("<engine-database", "bad XML"),
        ('<engine dia="24" len="70" initWt="20" propWt="10"/>', "no code="),
        ('<engine code="X1" len="70" initWt="20" propWt="10"/>', "no dia="),
        ('<engine code="X1" dia="24" len="70" initWt="10" propWt="20"/>', "may be swapped"),
        (
            '<engine code="X1" dia="24" len="70" initWt="20" propWt="10"><data/></engine>',
            "no <eng-data>",
        ),
        (
            '<engine code="X1" dia="24" len="70" initWt="20" propWt="10"><data>'
            '<eng-data t="0.5" f="3"/><eng-data t="0.4" f="0"/></data></engine>',
            "times must increase",
        ),
    ],
)
def test_bad_rse_files_say_what_to_fix(text, message):
    from apogee.motor import parse_rse

    with pytest.raises(MotorFileError, match=message):
        parse_rse(text)
