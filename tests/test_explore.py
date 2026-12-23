import io
import json

import pytest

from apogee import load_rocket
from apogee.cli import example_path, main
from apogee.environment import LaunchSite
from apogee.explore import FORMAT, explore, motor_key, run_file
from apogee.flight import simulate
from apogee.motors import MotorCatalog


@pytest.fixture(scope="module")
def ab():
    return load_rocket(example_path("kestrel-airbrakes.yaml"))


@pytest.fixture(scope="module")
def catalog():
    return MotorCatalog.load(use_env=False)


@pytest.fixture(scope="module")
def space(ab, catalog):
    motors = [catalog.get("L2200G"), catalog.get("M1670")]
    return explore(ab, motors, winds=[0, 6], targets=[4400, 3500], dt=0.05, workers=1)


def test_grid_has_every_combination(space):
    m = space.manifest
    assert m["format"] == FORMAT and m["version"] == 1
    assert m["winds"] == [0.0, 6.0]
    assert m["targets"] == [None, 3500.0, 4400.0]
    assert [x["key"] for x in m["motors"]] == ["aerotech-l2200g", "cesaroni-m1670"]
    assert len(m["runs"]) == 2 * 2 * 3 == len(space.files)
    keys = {(r["motor"], r["wind"], r["target"]) for r in m["runs"]}
    assert len(keys) == 12
    for r in m["runs"]:
        assert r["file"] == run_file(r["motor"], r["wind"], r["target"])
        assert space.files[r["file"]]["format"] == "apogee-flight"


def test_default_is_the_rockets_own_motor(space):
    # Kestrel AB flies an M1670; middle of two winds is the second; highest target
    assert space.manifest["default"] == {"motor": "cesaroni-m1670", "wind": 6.0, "target": 4400.0}


def run_of(space, motor, wind, target):
    return next(
        r
        for r in space.manifest["runs"]
        if r["motor"] == motor and r["wind"] == wind and r["target"] == target
    )


def test_passive_run_matches_a_direct_simulation(space, ab, catalog):
    r = run_of(space, "cesaroni-m1670", 0.0, None)
    direct = simulate(ab.with_target(None), LaunchSite(), dt=0.05, airbrakes=False)
    assert r["apogee"] == pytest.approx(direct.apogee, abs=0.06)
    assert r["miss"] is None and r["passive_apogee"] == r["apogee"]
    doc = space.files[r["file"]]
    assert doc.get("airbrakes") is None


def test_airbrakes_hit_a_reachable_target_and_record_the_passive_apogee(space):
    passive = run_of(space, "cesaroni-m1670", 6.0, None)
    hit = run_of(space, "cesaroni-m1670", 6.0, 4400.0)
    assert passive["apogee"] > 4400  # reachable: the brakes only take height away
    assert abs(hit["miss"]) < 15
    assert hit["passive_apogee"] == passive["apogee"]
    assert space.files[hit["file"]]["airbrakes"]["passive_apogee"] == passive["apogee"]
    # A target above the passive apogee is missed short; the brakes stay shut.
    short = run_of(space, "aerotech-l2200g", 0.0, 4400.0)
    assert short["passive_apogee"] < 4400
    assert short["apogee"] == pytest.approx(short["passive_apogee"], abs=1.0)


def test_wind_lowers_apogee_and_carries_the_rocket_downwind(space):
    calm = run_of(space, "cesaroni-m1670", 0.0, None)
    windy = run_of(space, "cesaroni-m1670", 6.0, None)
    assert windy["apogee"] < calm["apogee"]  # weathercocking into a 6 m/s west wind
    assert windy["landing_distance"] > calm["landing_distance"] + 500
    assert 45 < windy["landing_bearing"] < 135  # lands east of the pad


def test_checks_come_from_the_motor_finder(space):
    for r in space.manifest["runs"]:
        assert r["status"] in {"ok", "warn", "fail"}
        assert all(level != "ok" for _, level, _ in r["checks"])


def test_motor_metadata_and_curve(space, catalog):
    m1670 = next(m for m in space.manifest["motors"] if m["key"] == "cesaroni-m1670")
    motor = catalog.get("M1670").motor
    assert m1670["impulse"] == pytest.approx(motor.total_impulse, abs=0.1)
    assert m1670["class"] == "M"
    curve = m1670["curve"]
    assert curve[0][0] == 0.0 and curve[-1][0] == pytest.approx(motor.time[-1], abs=1e-3)
    assert max(f for _, f in curve) <= motor.peak_thrust + 0.1


def test_write_round_trips(space, tmp_path):
    path = space.write(tmp_path / "designs")
    doc = json.loads(path.read_text())
    assert doc == json.loads(json.dumps(space.manifest))
    assert len(list(path.parent.glob("*.json"))) == len(space.files) + 1


def test_rejects_bad_grids(ab, catalog):
    kestrel = load_rocket(example_path("rocket.yaml"))
    m = [catalog.get("M1670")]
    with pytest.raises(ValueError, match="no airbrakes"):
        explore(kestrel, m, [0], [3000], workers=1)
    with pytest.raises(ValueError, match="does not fit"):
        explore(ab, [catalog.get("K400C")], [0], workers=1)
    with pytest.raises(ValueError, match="zero or more"):
        explore(ab, m, [-1], workers=1)
    with pytest.raises(ValueError, match="no motors"):
        explore(ab, [], [0], workers=1)
    with pytest.raises(ValueError, match="not in the grid"):
        explore(ab, m, [0], default=("cesaroni-m1670", 4.0, None), dt=0.05, workers=1)


def test_motor_key(catalog):
    assert motor_key(catalog.get("M1670")) == "cesaroni-m1670"


def test_cli_explore(tmp_path):
    out = io.StringIO()
    code = main(
        [
            "explore",
            "--motors",
            "M1670",
            "--winds",
            "0",
            "--targets",
            "4400",
            "--dt",
            "0.05",
            "--workers",
            "1",
            "--out",
            str(tmp_path / "d"),
        ],
        out=out,
    )
    text = out.getvalue()
    assert code == 0, text
    assert "1 motors × 1 winds × 2 settings = 2 flights" in text
    assert "→ 4,400" in text
    assert (tmp_path / "d" / "designs.json").exists()
    assert (tmp_path / "d" / "cesaroni-m1670-w0-t4400.json").exists()


def test_cli_explore_unknown_motor(tmp_path, capsys):
    out = io.StringIO()
    code = main(["explore", "--motors", "Z9", "--out", str(tmp_path)], out=out)
    assert code == 2
    assert "no motor called 'Z9'" in capsys.readouterr().err
