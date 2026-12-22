"""Drag tables that replace the drag build-up: CSV, inline, and in flight."""

from dataclasses import replace

import numpy as np
import pytest

from apogee.aero import Aerodynamics
from apogee.cli import example_path
from apogee.dragcurve import DragCurve, DragCurveError, load_drag_curve, parse_drag_csv
from apogee.flight import simulate
from apogee.rocket import RocketFileError, load_rocket, rocket_from_dict


def test_csv_columns_comments_and_interpolation():
    curve = parse_drag_csv(
        "# wind tunnel, 2026\nMach, Cd power off, Cd power on\n0.1, 0.50, 0.40\n0.9, 0.70, 0.60\n"
    )
    assert curve.cd(0.5) == pytest.approx(0.60)
    assert curve.cd(0.5, thrusting=True) == pytest.approx(0.50)
    assert curve.cd(0.0) == 0.50 and curve.cd(2.0) == 0.70  # held flat past the ends
    assert curve.mach_range == (0.1, 0.9)


def test_without_a_motor_on_column_the_same_cd_is_used_throughout():
    curve = parse_drag_csv("mach,cd\n0.1,0.5\n1.0,0.7\n")
    assert curve.cd(0.4, thrusting=True) == curve.cd(0.4)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "no data"),
        ("speed,drag\n1,2\n", "needs a Mach column"),
        ("mach,cd\n0.1,0.5\n", "at least two"),
        ("mach,cd\n0.5,0.5\n0.3,0.6\n", "must increase"),
        ("mach,cd\n0.1,0.5\n0.3,-0.1\n", "positive"),
        ("mach,cd\n0.1,0.5\n0.3,abc\n", "row 2"),
        ("mach,cd\n0.1,0.5\n0.3,50\n", "implausibly high"),
    ],
)
def test_bad_tables_say_what_to_fix(text, message):
    with pytest.raises(DragCurveError, match=message):
        parse_drag_csv(text)


def test_missing_file():
    with pytest.raises(FileNotFoundError, match="drag curve file not found"):
        load_drag_curve("/nonexistent/cd.csv")


def test_a_rocket_file_takes_a_csv_or_an_inline_table(tmp_path):
    rocket = load_rocket(example_path("rocket.yaml"))
    (tmp_path / "cd.csv").write_text("mach,cd\n0,0.4\n3,0.4\n")
    base = {
        "name": "Box",
        "components": [
            {
                "nose_cone": {
                    "shape": "ogive",
                    "length": "300mm",
                    "diameter": "54mm",
                    "thickness": "2mm",
                    "material": "pla",
                }
            },
            {
                "body_tube": {
                    "length": "600mm",
                    "diameter": "54mm",
                    "thickness": "1mm",
                    "material": "cardboard",
                }
            },
        ],
    }
    from_csv = rocket_from_dict({**base, "drag_curve": "cd.csv"}, tmp_path)
    inline = rocket_from_dict({**base, "drag_curve": {"mach": [0, 3], "cd": [0.4, 0.4]}})
    for r in (from_csv, inline):
        assert Aerodynamics(r).drag(0.7, thrusting=True).total == pytest.approx(0.4)
    breakdown = Aerodynamics(from_csv).drag(0.7)
    assert breakdown.modelled != pytest.approx(0.4)  # the build-up stays for comparison
    assert rocket.drag_curve is None


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("missing.csv", "not found"),
        ({"mach": [0, 1]}, "give 'mach' and 'cd'"),
        ({"mach": [0, 1], "cd": [0.5, "x"]}, "numbers only"),
        ({"mach": [0, 1], "cd": [0.5, 0.5], "cdd": [1, 2]}, "unknown key"),
        (3, "CSV file name"),
    ],
)
def test_bad_drag_curve_settings(tmp_path, value, message):
    data = {
        "components": [
            {
                "nose_cone": {
                    "shape": "ogive",
                    "length": "300mm",
                    "diameter": "54mm",
                    "thickness": "2mm",
                    "material": "pla",
                }
            },
            {
                "body_tube": {
                    "length": "600mm",
                    "diameter": "54mm",
                    "thickness": "1mm",
                    "material": "cardboard",
                }
            },
        ],
        "drag_curve": value,
    }
    with pytest.raises(RocketFileError, match=f"drag_curve: .*{message}"):
        rocket_from_dict(data, tmp_path)


def test_a_drag_table_equal_to_the_build_up_flies_the_same():
    rocket = load_rocket(example_path("rocket.yaml"))
    aero = Aerodynamics(rocket)
    mach = np.linspace(0.0, 2.0, 401)
    # The build-up at sea level; the flight's own Reynolds number changes with
    # height, so the two agree closely rather than exactly.
    table = DragCurve(
        mach,
        np.array([aero.drag(max(m, 1e-3)).total for m in mach]),
        np.array([aero.drag(max(m, 1e-3), thrusting=True).total for m in mach]),
    )
    plain = simulate(rocket, dt=0.02)
    tabled = simulate(replace(rocket, drag_curve=table), dt=0.02)
    assert tabled.apogee == pytest.approx(plain.apogee, rel=0.01)
    # and more drag flies lower
    heavier = replace(table, coast=table.coast * 1.2, thrusting=table.thrusting * 1.2)
    assert simulate(replace(rocket, drag_curve=heavier), dt=0.02).apogee < tabled.apogee - 100
