"""Apogee against OpenRocket 23.09: the reference in validation/openrocket/.

The reference was produced by ``validation/openrocket_reference.py``, which runs
OpenRocket itself on ``examples/kestrel.ork``. These tests hold Apogee to the
agreement reported in ``docs/validation.md`` so that a change that moves it away
fails here. OpenRocket is not needed to run them.
"""

import csv
import json
import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from apogee.aero import Aerodynamics
from apogee.cli import example_path
from apogee.dragcurve import DragCurve
from apogee.environment import LaunchSite, Wind
from apogee.flight import simulate
from apogee.openrocket import read_ork
from apogee.rocket import load_rocket
from apogee.rotation import rotate

REF_DIR = Path(__file__).parents[1] / "validation" / "openrocket"
REF = json.loads((REF_DIR / "kestrel.json").read_text())


@pytest.fixture(scope="module")
def kestrel():
    return read_ork(example_path("kestrel.ork")).rocket()


def site_for(case):
    return LaunchSite(
        rail_length=case["rail_length"],
        tilt=case["tilt"],
        heading=case["heading"],
        wind=Wind(speed=case["wind_speed"], direction=case["wind_from"], exponent=0.0),
    )


def openrocket_drag():
    return DragCurve(
        np.array([a["mach"] for a in REF["aero"]]), np.array([a["cd"] for a in REF["aero"]])
    )


@pytest.fixture(scope="module")
def same_drag(kestrel):
    """Every case flown with OpenRocket's drag table: only the mechanics differ."""
    rocket = replace(kestrel, drag_curve=openrocket_drag())
    return {name: simulate(rocket, site_for(case)) for name, case in REF["flights"].items()}


def test_mass_and_cg_match(kestrel):
    m = REF["mass"]
    dry, wet = kestrel.dry_mass_properties(), kestrel.mass_properties(0.0)
    assert dry.mass == pytest.approx(m["dry"], rel=0.002)
    assert wet.mass == pytest.approx(m["liftoff"], rel=0.002)
    assert dry.cg == pytest.approx(m["dry_cg"], abs=0.002)
    assert wet.cg == pytest.approx(m["liftoff_cg"], abs=0.002)


def test_subsonic_cp_and_normal_force_slope_match(kestrel):
    aero = Aerodynamics(kestrel)
    for row in REF["aero"]:
        if row["mach"] <= 0.8:
            assert aero.center_of_pressure(row["mach"]) == pytest.approx(row["cp"], abs=0.008)
            assert aero.cn_alpha(row["mach"]) == pytest.approx(row["cn_alpha"], rel=0.001)


def test_supersonic_fin_lift_is_the_documented_difference(kestrel):
    # Apogee's linear supersonic fin theory gives more lift than OpenRocket's
    # third-order method above Mach 1.3 (docs/validation.md); if this flips,
    # the explanation there needs revisiting.
    aero = Aerodynamics(kestrel)
    row = next(r for r in REF["aero"] if abs(r["mach"] - 1.5) < 1e-6)
    assert 1.05 < aero.cn_alpha(1.5) / row["cn_alpha"] < 1.35


def test_power_off_drag_matches_across_the_mach_range(kestrel):
    aero = Aerodynamics(kestrel)
    for row in REF["aero"]:
        assert aero.drag(row["mach"]).total == pytest.approx(row["cd"], rel=0.03), row["mach"]


@pytest.mark.parametrize("case", sorted(REF["flights"]))
def test_with_the_same_drag_the_flights_agree(same_drag, case):
    ours, ref = same_drag[case], REF["flights"][case]
    assert ours.apogee == pytest.approx(ref["apogee"], rel=0.002)
    assert ours.time_to_apogee == pytest.approx(ref["time_to_apogee"], rel=0.003)
    assert ours.max_speed[0] == pytest.approx(ref["max_speed"], rel=0.002)
    assert ours.rail_exit_speed == pytest.approx(ref["rail_exit_speed"], rel=0.005)
    assert ours.flight_time == pytest.approx(ref["landing_time"], rel=0.008)


def test_weathercocking_matches_openrocket(same_drag):
    # The gap with RocketPy (docs/validation.md) is not in OpenRocket: off a
    # vertical rail in a 4 m/s crosswind both turn into the wind alike.
    flight = same_drag["crosswind"]
    with (REF_DIR / "kestrel-crosswind.csv").open() as fh:
        rows = [{k: float(v) for k, v in r.items() if v} for r in csv.DictReader(fh)]
    ref = REF["flights"]["crosswind"]
    top = min(rows, key=lambda r: abs(r["time"] - ref["time_to_apogee"]))
    at2 = min(rows, key=lambda r: abs(r["time"] - 2.0))
    tr = flight.trajectory
    pos = tr.position
    i2 = int(np.argmin(np.abs(tr.t - 2.0)))
    axis = rotate(tr.attitude[i2], [1.0, 0.0, 0.0])
    tilt = math.degrees(math.acos(axis[2] / np.linalg.norm(axis)))
    assert tilt == pytest.approx(90.0 - math.degrees(at2["theta"]), abs=0.25)
    drift = pos[int(np.argmax(pos[:, 2])), 0]
    assert drift < 0.0 and top["east"] < 0.0  # both upwind at apogee
    assert drift == pytest.approx(top["east"], abs=35.0)
    assert flight.landing_distance == pytest.approx(
        math.hypot(ref["landing_east"], ref["landing_north"]), rel=0.05
    )


def test_own_drag_flies_higher_by_the_motor_on_base_drag(kestrel):
    # OpenRocket 23.09 keeps the full base drag while the motor burns; Apogee
    # removes the part the nozzle fills. That is the whole apogee difference.
    ours = simulate(kestrel, site_for(REF["flights"]["calm"]))
    ratio = ours.apogee / REF["flights"]["calm"]["apogee"]
    assert 1.02 < ratio < 1.05
    no_motor_on = replace(
        kestrel,
        drag_curve=DragCurve(
            np.linspace(0.01, 2.5, 250),
            np.array([Aerodynamics(kestrel).drag(m).total for m in np.linspace(0.01, 2.5, 250)]),
        ),
    )
    flat = simulate(no_motor_on, site_for(REF["flights"]["calm"]))
    assert flat.apogee == pytest.approx(REF["flights"]["calm"]["apogee"], rel=0.01)


# Motor finder and stability: Kestrel on each of the twelve catalogue motors that
# `apogee pick --adapters` flies, flown by OpenRocket with its own thrust curves.
MOTOR_FLIGHTS = REF["motor_flights"]


def openrocket_motor(m):
    from apogee.motor import Motor

    return Motor(
        designation=m["common_name"],
        manufacturer=m["manufacturer"],
        diameter=m["diameter"],
        length=m["length"],
        delays=(),
        propellant_mass=m["launch_mass"] - m["burnout_mass"],
        loaded_mass=m["launch_mass"],
        time=np.array(m["time"]),
        thrust=np.array(m["thrust"]),
    )


@pytest.fixture(scope="module")
def catalogue_flights():
    """Each motor flown as `apogee pick` flies it: catalogue curve, Apogee's own drag."""
    from apogee.motors import MotorCatalog

    kestrel = load_rocket(example_path("rocket.yaml"))
    catalog = MotorCatalog.load(use_env=False)
    out = {}
    for name in MOTOR_FLIGHTS:
        (entry,) = catalog.search(name)
        out[name] = simulate(kestrel.with_motor(entry.motor), LaunchSite(), airbrakes=False)
    return out


def test_all_twelve_pick_motors_are_in_the_reference():
    assert len(MOTOR_FLIGHTS) == 12
    assert {"Cesaroni M1670", "AeroTech M650W", "Cesaroni K360"} <= set(MOTOR_FLIGHTS)


@pytest.mark.parametrize("name", sorted(MOTOR_FLIGHTS))
def test_same_curve_and_drag_fly_to_the_same_apogee(kestrel, name):
    ref = MOTOR_FLIGHTS[name]
    rocket = replace(kestrel, drag_curve=openrocket_drag()).with_motor(
        openrocket_motor(ref["motor"])
    )
    ours = simulate(rocket, LaunchSite(), dt=0.02, airbrakes=False)
    assert ours.apogee == pytest.approx(ref["apogee"], rel=0.004)
    assert ours.rail_exit_speed == pytest.approx(ref["rail_exit_speed"], rel=0.02)


def test_motor_ranking_matches_openrocket(catalogue_flights):
    ours = sorted(MOTOR_FLIGHTS, key=lambda n: -catalogue_flights[n].apogee)
    theirs = sorted(MOTOR_FLIGHTS, key=lambda n: -MOTOR_FLIGHTS[n]["apogee"])
    # The only swap is K650 / K828FJ: Apogee's K828FJ curve (RocketPy's file)
    # carries 2,072 N·s, OpenRocket's 2,160 N·s, so they are different motors.
    swapped = [i for i, (a, b) in enumerate(zip(ours, theirs, strict=True)) if a != b]
    assert {ours[i] for i in swapped} <= {"Cesaroni K650", "AeroTech K828FJ"}


@pytest.mark.parametrize("name", sorted(MOTOR_FLIGHTS))
def test_stability_through_the_flight_matches_openrocket(catalogue_flights, name):
    from apogee.stability import stability_history

    stem = "kestrel-motor-" + "-".join(name.split())
    with (REF_DIR / f"{stem}.csv").open() as fh:
        rows = [r for r in csv.DictReader(fh) if r["stability"]]
    t_or = np.array([float(r["time"]) for r in rows])
    s_or = np.array([float(r["stability"]) for r in rows])
    stab = stability_history(catalogue_flights[name])
    window = stab.in_window & (stab.t >= stab.rail_exit_time + 0.1)
    gap = np.abs(stab.margin[window] - np.interp(stab.t[window], t_or, s_or))
    assert gap.max() < 0.25  # calibres, through the whole ascent
    assert stab.burnout_margin == pytest.approx(np.interp(stab.burnout_time, t_or, s_or), abs=0.1)
