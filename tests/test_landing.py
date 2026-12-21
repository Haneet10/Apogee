"""Landing-zone map: layered wind, sigma ellipses, probability grid, field checks."""

import io
import json
import math

import numpy as np
import pytest

from apogee.cli import example_path, main
from apogee.environment import LaunchSite, Wind, WindProfileError, load_wind_profile
from apogee.flight import simulate
from apogee.landing import (
    Field,
    FieldFileError,
    dispersion_map,
    ellipse_outline,
    landing_grid,
    load_field,
    sigma_ellipses,
    sigma_probability,
)
from apogee.montecarlo import monte_carlo
from apogee.rocket import load_rocket

FAST = {"dt": 0.05, "descent_dt": 0.5}


@pytest.fixture(scope="module")
def kestrel():
    return load_rocket(example_path("rocket.yaml"))


# --- Layered wind ---------------------------------------------------------------


def test_layers_interpolate_components_not_angles():
    # 350° to 10° must veer through north, not swing round through south
    w = Wind(layers=((100, 10, 350), (200, 10, 10)))
    e, n, _ = w.velocity(150)
    assert e == pytest.approx(0.0, abs=1e-12)
    assert n == pytest.approx(-10 * math.cos(math.radians(10)))  # blowing south


def test_layers_hold_above_the_top_and_fall_to_calm_at_the_ground():
    w = Wind.from_layers([(50, 6, 270), (1000, 12, 270)])
    assert w.speed_at(5000) == pytest.approx(12.0)
    assert w.speed_at(0) == 0.0
    # power law below the lowest layer, matching the plain Wind's shape
    assert w.speed_at(10) == pytest.approx(6 * (10 / 50) ** (1 / 7))
    assert w.speed == pytest.approx(w.speed_at(10))
    assert w.direction == pytest.approx(270)


def test_single_layer_matches_the_power_law_wind_below_it():
    layered = Wind.from_layers([(1000, 10, 200)])
    plain = Wind(speed=10 * (10 / 1000) ** (1 / 7), direction=200)
    for h in (2, 10, 300, 999):
        np.testing.assert_allclose(layered.velocity(h), plain.velocity(h), atol=1e-12)


def test_scaled_turns_and_scales_a_profile():
    w = Wind.from_layers([(10, 4, 270), (1000, 8, 300)])
    s = w.scaled(6.0, 280.0)
    assert s.speed == 6.0
    assert s.layers[1][1] == pytest.approx(12.0)
    assert s.layers[1][2] == pytest.approx(310.0)
    assert s.speed_at(10) == pytest.approx(6.0)
    plain = Wind(speed=3, direction=90).scaled(5, 100)
    assert (plain.speed, plain.direction) == (5, 100)


@pytest.mark.parametrize(
    "layers, message",
    [
        (((100, 5, 270), (50, 6, 270)), "increase"),
        (((100, -1, 270),), "zero or positive"),
        (((100, math.nan, 270),), "finite"),
    ],
)
def test_bad_layers_are_refused(layers, message):
    with pytest.raises(ValueError, match=message):
        Wind(layers=layers)


def test_load_wind_profile_reads_units_and_comments(tmp_path):
    p = tmp_path / "w.csv"
    p.write_text("# sounding\nheight_ft, speed_kt, direction\n33, 10, 180\n3281, 20, 200  # top\n")
    w = load_wind_profile(p)
    assert w.layers[0][0] == pytest.approx(10.06, abs=0.01)
    assert w.layers[1][1] == pytest.approx(20 * 0.514444, rel=1e-4)
    assert w.direction == pytest.approx(180, abs=0.5)


@pytest.mark.parametrize(
    "header",
    [
        "height_m, wind_speed, wind_from",
        "z, wind speed [m/s], wind_from_deg",
        "altitude (m), v, bearing",
    ],
)
def test_load_wind_profile_reads_multi_word_column_names(tmp_path, header):
    p = tmp_path / "w.csv"
    p.write_text(f"{header}\n10, 4, 270\n500, 8, 280\n")
    w = load_wind_profile(p)
    assert w.layers == ((10.0, 4.0, 270.0), (500.0, 8.0, 280.0))


def test_load_wind_profile_explains_problems(tmp_path):
    p = tmp_path / "w.csv"
    p.write_text("height, speed\n10, 4\n")
    with pytest.raises(WindProfileError, match="direction"):
        load_wind_profile(p)
    p.write_text("height, speed, direction\n10, four, 270\n")
    with pytest.raises(WindProfileError, match="row 2"):
        load_wind_profile(p)
    with pytest.raises(WindProfileError, match="cannot read"):
        load_wind_profile(tmp_path / "missing.csv")


def test_example_profile_drifts_further_than_its_surface_wind(kestrel):
    profile = load_wind_profile(example_path("winds-aloft.csv"))
    layered = simulate(kestrel, LaunchSite(wind=profile), **FAST)
    surface = simulate(
        kestrel, LaunchSite(wind=Wind(speed=profile.speed, direction=profile.direction)), **FAST
    )
    assert layered.landing_distance > 1.3 * surface.landing_distance


# --- Ellipses and the grid ------------------------------------------------------


def test_sigma_probabilities_are_the_two_dimensional_ones():
    assert sigma_probability(1) == pytest.approx(0.39347, abs=1e-5)
    assert sigma_probability(2) == pytest.approx(0.86466, abs=1e-5)
    assert sigma_probability(3) == pytest.approx(0.98889, abs=1e-5)


def test_sigma_ellipses_hold_their_share_of_a_normal_cloud():
    rng = np.random.default_rng(11)
    # correlated cloud, long axis toward the north-east
    pts = rng.multivariate_normal([500, 200], [[90_000, 60_000], [60_000, 60_000]], 40_000)
    for e in sigma_ellipses(pts[:, 0], pts[:, 1]):
        held = np.mean(e.contains(pts[:, 0], pts[:, 1]))
        assert held == pytest.approx(e.probability, abs=0.01)
    assert 0 < sigma_ellipses(pts[:, 0], pts[:, 1])[0].bearing < 90


def test_ellipse_outline_lies_on_the_ellipse():
    e = sigma_ellipses(*np.random.default_rng(2).normal(0, [80, 20], (500, 2)).T)[2]
    rim = ellipse_outline(e, 36)
    inner = e.east + 0.999 * (rim[:, 0] - e.east), e.north + 0.999 * (rim[:, 1] - e.north)
    outer = e.east + 1.001 * (rim[:, 0] - e.east), e.north + 1.001 * (rim[:, 1] - e.north)
    assert e.contains(*inner).all() and not e.contains(*outer).any()


def test_grid_matches_the_normal_it_was_drawn_from():
    rng = np.random.default_rng(5)
    east, north = rng.normal(1000, 150, 3000), rng.normal(-200, 60, 3000)
    g = landing_grid(east, north, cell=25)
    assert g.p.sum() == pytest.approx(1.0, abs=0.01)
    # mean of the grid's distribution is the cloud's mean
    rows, cols = g.shape
    ce = g.east0 + (np.arange(cols) + 0.5) * g.cell
    cn = g.north0 + (np.arange(rows) + 0.5) * g.cell
    assert (g.p.sum(axis=0) * ce).sum() == pytest.approx(1000, abs=10)
    assert (g.p.sum(axis=1) * cn).sum() == pytest.approx(-200, abs=5)
    # the peak cell is near the centre, and its probability is close to the
    # normal density there (inflated by the kernel's own width)
    peak = g.at(1000, -200)
    exact = 25 * 25 / (2 * math.pi * 150 * 60)
    assert exact * 0.8 < peak < exact * 1.05
    assert g.at(1e6, 0) == 0.0


def test_grid_copes_with_a_degenerate_cloud():
    g = landing_grid(np.array([5.0, 5.0, 5.0, 5.0]), np.array([1.0, 1.0, 1.0, 1.0]))
    assert np.isfinite(g.p).all() and g.p.sum() == pytest.approx(1.0, abs=0.02)
    with pytest.raises(ValueError, match="at least 3"):
        landing_grid(np.array([1.0, 2.0]), np.array([0.0, 0.0]))


# --- Field ----------------------------------------------------------------------


SQUARE = Field([(0, 0), (100, 0), (100, 100), (0, 100)], name="Square")


def test_field_contains_and_signed_distance():
    assert SQUARE.area == pytest.approx(10_000)
    assert list(SQUARE.contains([50, 150, -1], [50, 50, 50])) == [True, False, False]
    np.testing.assert_allclose(
        SQUARE.distance([50, 10, 150, 103], [50, 50, 50, 104]), [50, 10, -50, -5]
    )


def test_field_handles_a_concave_outline():
    ell = Field([(0, 0), (100, 0), (100, 30), (30, 30), (30, 100), (0, 100)])
    assert ell.contains(15, 80)[0] and not ell.contains(80, 80)[0]
    assert ell.distance(80, 80)[0] == pytest.approx(-50.0)  # down to the inner edge y = 30


def test_field_check_reports_the_95_percent_margin():
    rng = np.random.default_rng(0)
    east, north = rng.normal(50, 8, 2000), rng.normal(50, 8, 2000)
    c = SQUARE.check(east, north)
    assert c.inside_fraction == 1.0
    assert c.fits_3_sigma
    assert c.distance_95 == pytest.approx(np.quantile(c.distances, 0.05))
    assert 20 < c.distance_95 < 50
    off = SQUARE.check(east + 60, north)
    assert off.inside_fraction < 0.2 and not off.fits_3_sigma and off.distance_95 < 0


def test_field_refuses_nonsense():
    with pytest.raises(ValueError, match="3 corners"):
        Field([(0, 0), (1, 1)])
    with pytest.raises(ValueError, match="no area"):
        Field([(0, 0), (1, 1), (2, 2)])


def test_load_field_csv_and_json(tmp_path):
    f = load_field(example_path("sod-farm.csv"))
    assert f.name == "Sod farm" and len(f.points) == 7 and f.contains(0, 0)[0]
    j = tmp_path / "range.json"
    j.write_text(
        json.dumps({"name": "Range", "boundary": [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]})
    )
    r = load_field(j)
    assert r.name == "Range" and len(r.points) == 4
    bad = tmp_path / "bad.csv"
    bad.write_text("x, y\n1, 2\n")
    with pytest.raises(FieldFileError, match="east and north"):
        load_field(bad)


# --- The map document and the CLI -------------------------------------------------


@pytest.fixture(scope="module")
def dispersion(kestrel):
    site = LaunchSite(wind=Wind(speed=4.0, direction=270.0))
    return monte_carlo(kestrel, site, runs=12, seed=3, workers=1, **FAST)


def test_samples_carry_apogee_drift(dispersion):
    for s in dispersion.samples:
        assert 0 < s.apogee_drift < 2000
        assert s.flight_time > 100
    # a west wind weathercocks the rocket west: drift at apogee is upwind
    assert np.mean([s.apogee_east for s in dispersion.samples]) < 0


def test_dispersion_map_document(dispersion):
    field = Field([(-3000, -3000), (6000, -3000), (6000, 3000), (-3000, 3000)], name="Big")
    doc = dispersion_map(dispersion, rocket="Kestrel", site={"wind": {}}, field=field)
    json.dumps(doc, allow_nan=False)
    assert doc["format"] == "apogee-dispersion"
    assert [e["sigma"] for e in doc["ellipses"]] == [1, 2, 3]
    assert len(doc["runs"]) == 12
    g = doc["grid"]
    assert len(g["p"]) == g["rows"] and len(g["p"][0]) == g["cols"]
    assert 0.9 < sum(map(sum, g["p"])) <= 1.001
    assert doc["field"]["inside_fraction"] == 1.0 and doc["field"]["fits_3_sigma"] is not None
    assert doc["stats"]["apogee"]["p5"] <= doc["stats"]["apogee"]["p95"]


def test_cli_dispersion_map_field_and_table(tmp_path):
    out = io.StringIO()
    path = tmp_path / "map.json"
    code = main(
        [
            "dispersion",
            "--wind-profile",
            str(example_path("winds-aloft.csv")),
            "--field",
            str(example_path("sod-farm.csv")),
            "--runs",
            "6",
            "--workers",
            "1",
            "--dt",
            "0.05",
            "-o",
            "none",
            "--map",
            str(path),
            "--table",
            "3",
        ],
        out=out,
    )
    text = out.getvalue()
    assert code == 0, text
    assert "wind profile, 8 layers" in text
    assert "3σ" in text and "98.9" in text
    assert "Sod farm" in text and "Inside" in text
    assert "The 3 farthest landings" in text
    doc = json.loads(path.read_text())
    assert doc["site"]["wind"]["layered"] is True
    assert doc["field"]["name"] == "Sod farm"


def test_cli_into_wind_needs_a_tilt(capsys):
    code = main(["simulate", "--wind", "4", "--into-wind", "-o", "none"], out=io.StringIO())
    assert code != 0
    assert "--tilt" in capsys.readouterr().err


def test_into_wind_leans_the_rail_upwind(tmp_path):
    out = io.StringIO()
    assert (
        main(
            ["simulate", "--wind", "4", "--tilt", "3", "--into-wind", "--dt", "0.05", "-o", "none"],
            out=out,
        )
        == 0
    )
    assert "tilted 3° to W" in out.getvalue()


# --- Tracks and replays (the viewer's range map) -----------------------------------


def test_every_run_has_a_track_that_ends_at_its_landing(dispersion):
    assert set(dispersion.tracks) == {0, *(s.run for s in dispersion.samples)}
    for s in dispersion.samples:
        track = dispersion.tracks[s.run]
        assert 10 <= len(track) <= 42
        assert track[0][2] == pytest.approx(0.0, abs=1.0)  # on the rail
        e, n, u = track[-1]
        assert (e, n) == pytest.approx((s.east, s.north), abs=1e-6)
        assert u == pytest.approx(0.0, abs=1e-6)
        # apogee is always one of the kept points
        assert max(p[2] for p in track) == pytest.approx(s.apogee, abs=1e-6)


def test_ground_track_spaces_points_along_the_path(kestrel):
    from apogee.montecarlo import ground_track

    flight = simulate(kestrel, LaunchSite(wind=Wind(speed=4.0, direction=270.0)), **FAST)
    track = np.array(ground_track(flight, points=30))
    gaps = np.linalg.norm(np.diff(track, axis=0), axis=1)
    path = np.linalg.norm(np.diff(flight.trajectory.position, axis=0), axis=1).sum()
    # no gap is much longer than an even share of the path (apogee may split one)
    assert gaps.max() < 1.6 * path / 29
    with pytest.raises(ValueError, match="at least 2"):
        ground_track(flight, points=1)


def test_fly_sample_replays_the_same_flight(kestrel, dispersion):
    from apogee.montecarlo import fly_sample

    site = LaunchSite(wind=Wind(speed=4.0, direction=270.0))
    s = dispersion.samples[4]
    again = fly_sample(kestrel, site, s, **FAST)
    assert again.apogee == pytest.approx(s.apogee, abs=1e-9)
    landing = again.landing
    assert landing is not None
    assert float(landing.position[0]) == pytest.approx(s.east, abs=1e-9)


def test_dispersion_map_carries_tracks_and_replay_links(dispersion):
    doc = dispersion_map(
        dispersion,
        rocket="Kestrel",
        site={"wind": {}},
        replays={0: "r/run-000.json", 3: "r/run-003.json"},
    )
    assert doc["version"] == 2
    runs = {r["run"]: r for r in doc["runs"]}
    assert runs[3]["replay"] == "r/run-003.json" and "replay" not in runs[2]
    assert doc["nominal"]["replay"] == "r/run-000.json"
    last = runs[5]["track"][-1]
    assert last[:2] == [round(runs[5]["east"]), round(runs[5]["north"])]
    assert all(isinstance(v, int) for p in runs[5]["track"] for v in p)


def test_cli_writes_replays_next_to_the_map(tmp_path):
    out = io.StringIO()
    path = tmp_path / "site" / "landing.json"
    path.parent.mkdir()
    code = main(
        [
            "dispersion",
            "--wind",
            "4",
            "--runs",
            "3",
            "--workers",
            "1",
            "--dt",
            "0.05",
            "-o",
            "none",
            "--map",
            str(path),
            "--replays",
            str(tmp_path / "site" / "runs"),
        ],
        out=out,
    )
    assert code == 0, out.getvalue()
    assert "Wrote 4 replayable flights" in out.getvalue()
    doc = json.loads(path.read_text())
    assert doc["runs"][0]["replay"] == "runs/run-001.json"
    flight = json.loads((path.parent / doc["runs"][0]["replay"]).read_text())
    assert flight["format"] == "apogee-flight"
    assert flight["summary"]["apogee"] == pytest.approx(doc["runs"][0]["apogee"], abs=0.1)


def test_cli_replays_need_a_map(capsys):
    code = main(["dispersion", "--runs", "2", "--replays", "x", "-o", "none"], out=io.StringIO())
    assert code != 0
    assert "--map" in capsys.readouterr().err
