"""Error budget (apogee.budget): linear propagation checked against itself and a Monte Carlo run.

The Monte Carlo reference in validation/design/montecarlo.json is 1,000 scattered
Kestrel flights written by validation/design_report.py; docs/validation.md has the tables.
"""

import json
import math
from pathlib import Path

import numpy as np
import pytest

from apogee.budget import INPUTS, error_budget
from apogee.cli import example_path, main
from apogee.environment import LaunchSite, Wind
from apogee.montecarlo import Scatter, covariance_ellipse
from apogee.rocket import load_rocket

MC = json.loads(
    (Path(__file__).parents[1] / "validation" / "design" / "montecarlo.json").read_text()
)
SITE = LaunchSite(wind=Wind(speed=4.0, direction=270.0))


@pytest.fixture(scope="module")
def kestrel():
    return load_rocket(example_path("rocket.yaml"))


@pytest.fixture(scope="module")
def budget(kestrel):
    return error_budget(kestrel, SITE, dt=MC["dt"], descent_dt=MC["descent_dt"])


def test_one_contribution_per_input_in_order(budget):
    assert [c.name for c in budget.contributions] == [name for name, _ in INPUTS]
    assert budget.nominal.run == 0


def test_rail_heading_has_no_first_order_effect_on_a_vertical_rail(budget):
    heading = next(c for c in budget.contributions if c.name == "heading")
    assert heading.apogee == heading.east == heading.north == 0.0


def test_totals_are_root_sum_squares(budget):
    a = math.sqrt(sum(c.apogee**2 for c in budget.contributions))
    assert budget.apogee_sigma == pytest.approx(a)
    shares = [budget.share(c, "apogee") for c in budget.contributions]
    assert sum(shares) == pytest.approx(1.0)
    assert sum(budget.share(c, "landing") for c in budget.contributions) == pytest.approx(1.0)


def test_landing_covariance_is_the_sum_of_outer_products(budget):
    expected = sum(np.outer([c.east, c.north], [c.east, c.north]) for c in budget.contributions)
    np.testing.assert_allclose(budget.landing_covariance, expected)
    e = budget.ellipse(0.95)
    assert (e.east, e.north) == (budget.nominal.east, budget.nominal.north)


def test_covariance_ellipse_holds_its_probability():
    cov = np.array([[400.0**2, 0.6 * 400 * 150], [0.6 * 400 * 150, 150.0**2]])
    pts = np.random.default_rng(3).multivariate_normal([100.0, -50.0], cov, 40_000)
    for p in (0.393, 0.865, 0.95):
        e = covariance_ellipse(100.0, -50.0, cov, p)
        assert np.mean(e.contains(pts[:, 0], pts[:, 1])) == pytest.approx(p, abs=0.006)


def test_physics_signs(budget):
    c = {k.name: k for k in budget.contributions}
    assert c["drag"].apogee < 0 < c["thrust"].apogee  # more drag lower, more impulse higher
    assert c["dry_mass"].apogee < 0
    assert c["wind_speed"].east > 0  # a west wind carries it further east
    assert c["parachute_cd"].east > 0  # slower descent, longer drift
    assert c["wind_direction"].north < 0  # wind from WNW pushes the landing south
    assert budget.ranked("apogee")[0].name in {"drag", "thrust"}


def test_matches_the_monte_carlo_spread(budget):
    # The reference's own sampling uncertainty on a 1σ from 1,000 flights is about 4.4 %.
    assert budget.apogee_sigma == pytest.approx(MC["apogee_sigma"], rel=0.10)
    assert budget.landing_distance_sigma == pytest.approx(MC["landing_distance_sigma"], rel=0.10)
    e = budget.ellipse(0.95)
    ref = MC["ellipse_95"]
    assert e.semi_major == pytest.approx(ref["semi_major"], rel=0.10)
    assert e.semi_minor == pytest.approx(ref["semi_minor"], rel=0.10)


def test_monte_carlo_centre_shows_the_one_second_order_effect(budget):
    # Turning the wind by θ shortens the drift by cos θ; with θ ~ N(0, 15°) the mean
    # of cos θ is about 1 − σ²/2, so the scattered landings centre nearer the pad.
    sigma = math.radians(15.0)
    expected = budget.nominal.east * (1.0 - sigma**2 / 2.0)
    assert MC["ellipse_95"]["east"] == pytest.approx(expected, rel=0.015)
    assert MC["ellipse_95"]["east"] < budget.nominal.east


@pytest.mark.parametrize(
    ("name", "result"),
    [
        ("drag", "apogee"),
        ("thrust", "apogee"),
        ("dry_mass", "apogee"),
        ("wind_speed", "east"),
        ("wind_direction", "north"),
        ("tilt", "north"),
        ("parachute_cd", "east"),
    ],
)
def test_each_input_matches_the_slope_fitted_to_the_monte_carlo(budget, name, result):
    c = next(k for k in budget.contributions if k.name == name)
    fitted = MC["fitted"][name][result]
    assert getattr(c, result) == pytest.approx(fitted, rel=0.15, abs=8.0)


def test_no_scatter_no_budget(kestrel):
    b = error_budget(kestrel, SITE, scatter=Scatter.none(), dt=0.05, descent_dt=1.0, workers=1)
    assert b.apogee_sigma == 0.0 and b.landing_distance_sigma == 0.0
    assert all(b.share(c) == 0.0 for c in b.contributions)


def test_light_wind_is_not_pushed_below_calm(kestrel):
    light = LaunchSite(wind=Wind(speed=0.4, direction=270.0))
    only_wind = Scatter(**{**Scatter.none().__dict__, "wind_speed": 1.0})
    b = error_budget(kestrel, light, scatter=only_wind, dt=0.05, descent_dt=1.0, workers=1)
    wind = b.contributions[0]
    # one-sided step of 1.4 m/s, scaled to 1σ: still a finite eastward shift
    assert math.isfinite(wind.east) and wind.east > 0


def test_cli_budget(capsys, tmp_path):
    code = main(
        ["dispersion", "--wind", "4", "--runs", "3", "--dt", "0.05", "--workers", "1",
         "-o", "none", "--budget"]
    )  # fmt: skip
    text = capsys.readouterr().out
    assert code == 0
    assert "Error budget" in text and "Motor impulse" in text
    assert "matters most" in text
