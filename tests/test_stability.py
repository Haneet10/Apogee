import math

import numpy as np
import pytest

from apogee import load_rocket, simulate
from apogee.aero import Aerodynamics
from apogee.cli import example_path
from apogee.environment import LaunchSite, Wind
from apogee.stability import MARGINAL, StabilityHistory, stability_history


@pytest.fixture(scope="module")
def kestrel():
    return load_rocket(example_path("rocket.yaml"))


@pytest.fixture(scope="module")
def calm(kestrel):
    return stability_history(simulate(kestrel, dt=0.02))


@pytest.fixture(scope="module")
def windy(kestrel):
    site = LaunchSite(wind=Wind(speed=8.0))
    return site, stability_history(simulate(kestrel, site, dt=0.02))


def test_cg_follows_the_burning_motor(kestrel, calm):
    for t in (0.0, 1.0, 2.5, calm.burnout_time, 20.0):
        i = int(np.argmin(np.abs(calm.t - t)))
        assert calm.cg[i] == pytest.approx(kestrel.mass_properties(float(calm.t[i])).cg, abs=1e-9)
    assert calm.cg_travel == pytest.approx(
        kestrel.mass_properties(0.0).cg - kestrel.mass_properties(kestrel.burnout_time).cg,
        abs=2e-3,
    )


def test_static_margin_matches_barrowman_at_each_mach(kestrel, calm):
    aero = Aerodynamics(kestrel)
    for t in (0.5, 2.0, 3.3, 8.0):
        i = int(np.argmin(np.abs(calm.t - t)))
        expected = aero.stability_margin(t=float(calm.t[i]), mach=float(calm.mach[i]))
        # The CP is interpolated from a 120-point Mach table.
        assert calm.margin[i] == pytest.approx(expected, abs=5e-3)


def test_vertical_calm_flight_has_no_angle_of_attack(calm):
    assert float(np.abs(calm.alpha).max()) < 0.5
    np.testing.assert_allclose(calm.margin, calm.margin_aoa, atol=0.02)


def test_crosswind_angle_of_attack_at_rail_exit_is_the_velocity_triangle(windy):
    site, s = windy
    i = int(np.argmin(np.abs(s.t - s.rail_exit_time)))
    # On a vertical rail the rocket moves straight up; the air comes from the side.
    h = 5.0
    wind = float(np.linalg.norm(site.wind.velocity(h)))
    flight_speed = s.mach[i] * 340.29  # sea-level speed of sound, ISA
    vertical = math.sqrt(max(flight_speed**2 - wind**2, 0.0))
    expected = math.degrees(math.atan2(wind, vertical))
    assert s.alpha[i] == pytest.approx(expected, abs=0.6)


def test_angle_of_attack_pulls_the_cp_forward(windy):
    _, s = windy
    moving = s.alpha > 2.0
    assert moving.any()
    assert np.all(s.margin_aoa[moving] < s.margin[moving])
    assert s.minimum_with_aoa.margin < s.minimum.margin


def test_kestrel_is_stable_and_notes_the_gust(calm, windy):
    word, notes = calm.verdict()
    assert word == "stable" and notes == []
    assert calm.minimum.margin > 2.0
    assert calm.burnout_margin > calm.rail_exit_margin  # CG moves forward as it burns
    word, notes = windy[1].verdict()
    assert word == "stable"
    assert any("angle of attack" in n for n in notes)


def test_max_q_is_near_max_speed(calm):
    q, t, _ = calm.max_q
    i = int(np.argmax(calm.mach))
    assert abs(t - float(calm.t[i])) < 0.5
    assert q > 1.0e5


def _synthetic(margins, alpha=None):
    n = len(margins)
    t = np.linspace(0.0, 10.0, n)
    m = np.asarray(margins, dtype=float)
    return StabilityHistory(
        t=t,
        mach=np.full(n, 0.5),
        alpha=np.zeros(n) if alpha is None else np.asarray(alpha, dtype=float),
        cg=np.ones(n),
        cp=np.ones(n),
        cp_static=np.ones(n),
        margin=m,
        margin_aoa=m,
        q=np.zeros(n),
        in_window=t >= 1.0,
        diameter=0.1,
        rail_exit_time=1.0,
        burnout_time=3.0,
    )


@pytest.mark.parametrize(
    ("margins", "word"),
    [
        ([2.0, 2.0, 2.0, 2.5, 3.0], "stable"),
        ([2.0, 2.0, 0.6, 1.5, 2.0], "marginal"),
        ([2.0, 2.0, -0.2, 1.0, 2.0], "unstable"),
        ([4.0, 4.0, 4.0, 4.0, 4.0], "overstable"),
    ],
)
def test_verdict_thresholds(margins, word):
    assert _synthetic(margins).verdict()[0] == word


def test_margin_before_rail_exit_does_not_count():
    # Unstable while held by the rail at t = 0 only: still "stable".
    s = _synthetic([-1.0, 2.0, 2.0, 2.0, 2.0])
    assert s.verdict()[0] == "stable"
    assert s.minimum.margin == pytest.approx(2.0)
    assert MARGINAL == 1.0
