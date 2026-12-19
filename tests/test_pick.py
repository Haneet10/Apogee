import math
from dataclasses import replace

import numpy as np
import pytest

from apogee import load_rocket
from apogee.cli import example_path
from apogee.environment import LaunchSite
from apogee.motor import parse_eng
from apogee.motors import CatalogEntry, MotorCatalog
from apogee.pick import MIN_RAIL_EXIT_SPEED, pick_motors


@pytest.fixture(scope="module")
def kestrel():
    return load_rocket(example_path("rocket.yaml"))


@pytest.fixture(scope="module")
def catalog():
    return MotorCatalog.load(use_env=False)


# --- Fitting a motor in the mount ------------------------------------------------


def test_with_motor_keeps_the_overhang(kestrel, catalog):
    mount = kestrel.motor_mount
    for name in ("K1000T", "L2200G", "M650W"):
        motor = catalog.get(name).motor
        r = kestrel.with_motor(motor)
        aft = r.motor_position + motor.length
        assert aft == pytest.approx(mount.aft + kestrel.motor_overhang)
        assert r.motor is motor
    # Swapping back to the original motor reproduces the file exactly.
    again = kestrel.with_motor(catalog.get("M1670").motor)
    assert again.motor_position == pytest.approx(kestrel.motor_position)
    assert again.mass_properties(0.0).cg == pytest.approx(kestrel.mass_properties(0.0).cg)


def test_fit_reasons(kestrel, catalog):
    too_long = kestrel.motor_fit(catalog.get("M2245").motor)
    assert not too_long.fits and "1025 mm long" in too_long.reason
    too_wide = kestrel.motor_fit(catalog.get("M1520").motor)
    assert not too_wide.fits and "98 mm across" in too_wide.reason
    small = kestrel.motor_fit(catalog.get("K650").motor)
    assert small.fits and small.adapter and "75-to-54 mm adapter" in small.reason
    with pytest.raises(ValueError, match="1025 mm long"):
        kestrel.with_motor(catalog.get("M2245").motor)
    with pytest.raises(ValueError, match="adapter"):
        kestrel.with_motor(catalog.get("K650").motor, adapter=False)


def test_rocket_file_can_name_a_catalogue_motor(tmp_path, kestrel):
    text = example_path("rocket.yaml").read_text()
    text = text.replace("file: motors/Cesaroni_M1670.eng", "name: Cesaroni M1670")
    (tmp_path / "named.yaml").write_text(text)
    named = load_rocket(tmp_path / "named.yaml")
    assert named.motor.designation == kestrel.motor.designation
    np.testing.assert_allclose(named.motor.thrust, kestrel.motor.thrust)
    assert named.motor_position == pytest.approx(kestrel.motor_position)


def test_rocket_file_motor_shorthand_and_errors(tmp_path):
    from apogee.rocket import RocketFileError

    base = example_path("rocket.yaml").read_text()
    short = base.replace(
        "motor:\n  file: motors/Cesaroni_M1670.eng\n  overhang: 15mm", "motor: AeroTech L2200G"
    )
    (tmp_path / "a.yaml").write_text(short)
    assert load_rocket(tmp_path / "a.yaml").motor.designation == "L2200G"
    both = base.replace("file: motors", "name: M1670\n  file: motors")
    (tmp_path / "b.yaml").write_text(both)
    with pytest.raises(RocketFileError, match="not both"):
        load_rocket(tmp_path / "b.yaml")
    unknown = base.replace("file: motors/Cesaroni_M1670.eng", "name: Z9000")
    (tmp_path / "c.yaml").write_text(unknown)
    with pytest.raises(RocketFileError, match="no motor called"):
        load_rocket(tmp_path / "c.yaml")
    long = base.replace("file: motors/Cesaroni_M1670.eng", "name: M2245")
    (tmp_path / "d.yaml").write_text(long)
    assert any("1025 mm long" in w for w in load_rocket(tmp_path / "d.yaml").warnings)


# --- Flying the candidates --------------------------------------------------------


@pytest.fixture(scope="module")
def picks(kestrel, catalog):
    return pick_motors(kestrel, catalog, adapters=True, dt=0.05, workers=2)


def test_every_motor_is_flown_or_rejected(picks, catalog):
    names = {c.name for c in picks.candidates} | {r.entry.name for r in picks.rejected}
    assert names == {e.name for e in catalog}
    assert len(picks.candidates) == 12
    assert {r.entry.short_name for r in picks.rejected} == {"M1590", "M1520", "M2245", "M1939W"}


def test_without_target_ranks_by_apogee(picks):
    ok = [c for c in picks.candidates if c.status != "fail"]
    apogees = [c.apogee for c in ok]
    assert apogees == sorted(apogees, reverse=True)
    # More impulse in the same airframe goes higher (75 mm motors, no adapter).
    full = sorted((c for c in ok if not c.fit.adapter), key=lambda c: c.entry.motor.total_impulse)
    assert full[0].apogee < full[-1].apogee


def test_m1670_matches_a_plain_simulation(kestrel, picks):
    from apogee import simulate

    c = next(c for c in picks.candidates if c.entry.short_name == "M1670")
    plain = simulate(kestrel, dt=0.05, descent_dt=0.25)
    assert c.apogee == pytest.approx(plain.apogee, rel=1e-9)
    assert c.rail_exit_speed == pytest.approx(plain.rail_exit_speed, rel=1e-9)
    weight = kestrel.mass_properties(0.0).mass * 9.80665
    assert c.thrust_to_weight == pytest.approx(kestrel.motor.average_thrust / weight)


def test_weak_motors_are_flagged(picks):
    k260 = next(c for c in picks.candidates if c.entry.short_name == "K260")
    assert k260.status == "warn"
    assert any(p.name == "thrust-to-weight" for p in k260.problems)


def test_target_ranking_and_ceiling(kestrel, catalog):
    motors = catalog.search(diameter=0.075)
    result = pick_motors(kestrel, motors, target=3000.0, ceiling=4500.0, dt=0.05, workers=1)
    errors = [abs(c.apogee - 3000.0) for c in result.candidates if c.status != "fail"]
    assert errors == sorted(errors)
    assert result.best.entry.short_name == "L851"
    over = [c for c in result.candidates if c.apogee > 4500.0]
    assert over and all(c.status == "fail" for c in over)
    assert all(c in result.candidates[-len(over) :] for c in over)


def test_underpowered_motor_fails_the_safety_code(kestrel):
    (weak,) = parse_eng("J90-P 75 300 P 0.6 1.6 Test\n0.1 120\n6.0 100\n6.1 0\n")
    entry = CatalogEntry(weak, path=example_path("rocket.yaml"), bundled=False)
    result = pick_motors(kestrel, [entry], dt=0.05, workers=1)
    if result.candidates:
        c = result.candidates[0]
        assert c.status == "fail"
        assert any("Safety" in p.detail for p in c.problems)
    else:  # it never left the pad
        assert "did not fly" in result.rejected[0].reason
    assert result.best is None


def test_short_rail_warns(kestrel, catalog):
    site = LaunchSite(rail_length=0.5)
    result = pick_motors(kestrel, catalog.search("K400C"), site, adapters=True, dt=0.05, workers=1)
    (c,) = result.candidates
    assert c.rail_exit_speed < MIN_RAIL_EXIT_SPEED
    assert any(p.name == "rail exit" for p in c.problems)
    assert not math.isnan(c.min_margin)
    assert replace(c, checks=()).status == "ok"
