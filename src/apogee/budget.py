r"""Error budget: which uncertainty moves the apogee and the landing point most.

A Monte Carlo run (:func:`apogee.montecarlo.monte_carlo`) says *how much* the
flights scatter. :func:`error_budget` says *why*: it flies the rocket twice per
input, with that input one standard deviation above and below nominal and the
rest held at nominal, and takes half the difference as the input's 1σ
contribution::

    >>> from apogee import LaunchSite, Wind, load_rocket
    >>> from apogee.cli import example_path
    >>> kestrel = load_rocket(example_path("rocket.yaml"))
    >>> b = error_budget(kestrel, LaunchSite(wind=Wind(speed=4.0, direction=270)),
    ...                  dt=0.05, descent_dt=0.5, workers=1)
    >>> b.ranked("apogee")[0].label            # the input that matters most for apogee
    'Drag'
    >>> bool(150 < b.apogee_sigma < 300)       # metres, 1σ
    True

Method
------
First-order (linear) error propagation. For inputs ``x_i`` with standard
deviations ``σ_i`` and a result ``y``, the contribution of input ``i`` is the
central difference

    c_i = (y(x_i + σ_i) − y(x_i − σ_i)) / 2,

and with independent inputs the variance of ``y`` is ``Σ c_i²``. Each input's
share of the variance is ``c_i² / Σ c_j²``. For the landing point the
contributions are vectors ``(c_east, c_north)``, and their outer products sum
to the 2×2 covariance of the landing point, ``Σ c_i c_iᵀ``, which gives a
landing ellipse with no Monte Carlo at all (:meth:`ErrorBudget.ellipse`).

That is the classical uncertainty budget of the *GUM* (JCGM 100:2008, *Guide
to the expression of uncertainty in measurement*, §5.1.2 and §5.1.3 with the
sensitivity coefficients evaluated numerically). It is exact when the flight
responds linearly over ±1σ, and it costs 17 flights instead of hundreds.
Where the response is not linear the budget and the Monte Carlo disagree, so
comparing the two is a check on both (see ``docs/validation.md``).

Two inputs need care:

* A rail leaning one way at heading ``h`` is the same rail leaning the other
  way at ``h + 180°``, so the tilt is varied as a signed angle in the plane of
  the nominal heading. With a vertical rail the heading has no first-order
  effect and its contribution is zero.
* A wind speed cannot go below zero: if ``nominal − σ`` would, the lower flight
  is calm and the difference is scaled by the step actually taken.
"""

from __future__ import annotations

import math
import os
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np
from numpy.typing import NDArray

from apogee.environment import LaunchSite
from apogee.montecarlo import Ellipse, Sample, Scatter, _map, covariance_ellipse
from apogee.rocket import Rocket

__all__ = ["INPUTS", "Contribution", "ErrorBudget", "error_budget"]

INPUTS: tuple[tuple[str, str], ...] = (
    ("wind_speed", "Wind speed"),
    ("wind_direction", "Wind direction"),
    ("tilt", "Rail tilt"),
    ("heading", "Rail heading"),
    ("dry_mass", "Airframe mass"),
    ("thrust", "Motor impulse"),
    ("drag", "Drag"),
    ("parachute_cd", "Parachute Cd"),
)
"""Each :class:`~apogee.montecarlo.Scatter` field and its label in reports."""

_MULTIPLIERS = frozenset({"dry_mass", "thrust", "drag", "parachute_cd"})


@dataclass(frozen=True)
class Contribution:
    """One input's 1σ effect on the flight, all else at nominal.

    Attributes:
        name: The :class:`~apogee.montecarlo.Scatter` field.
        label: Its name in reports.
        sigma: The input's standard deviation, in its own units (m/s, degrees,
            or a fraction for the multipliers).
        apogee: Change in apogee [m] for +1σ.
        east: Change in the landing point east [m] for +1σ.
        north: Change in the landing point north [m] for +1σ.
        landing_distance: Change in the distance from the pad [m] for +1σ.
    """

    name: str
    label: str
    sigma: float
    apogee: float
    east: float
    north: float
    landing_distance: float

    @property
    def landing_shift(self) -> float:
        """How far +1σ moves the landing point, in any direction [m]."""
        return math.hypot(self.east, self.north)

    @property
    def sigma_text(self) -> str:
        """The 1σ input as people write it: ``±1 m/s``, ``±15°``, ``±5 %``."""
        if self.name in _MULTIPLIERS:
            return f"±{100.0 * self.sigma:g} %"
        if self.name == "wind_speed":
            return f"±{self.sigma:g} m/s"
        return f"±{self.sigma:g}°"


@dataclass(frozen=True)
class ErrorBudget:
    """The linearised uncertainty of a flight, input by input.

    Attributes:
        nominal: The nominal flight.
        contributions: One entry per input, in :data:`INPUTS` order.
    """

    nominal: Sample
    contributions: tuple[Contribution, ...]

    def _total(self, attr: str) -> float:
        return math.sqrt(sum(getattr(c, attr) ** 2 for c in self.contributions))

    @property
    def apogee_sigma(self) -> float:
        """1σ of the apogee from every input together [m]."""
        return self._total("apogee")

    @property
    def landing_distance_sigma(self) -> float:
        """1σ of the distance from the pad to the landing point [m]."""
        return self._total("landing_distance")

    @property
    def landing_covariance(self) -> NDArray[np.float64]:
        """2×2 covariance of the landing point (east, north) [m²]."""
        c = np.array([[k.east, k.north] for k in self.contributions], dtype=np.float64)
        cov: NDArray[np.float64] = c.T @ c
        return cov

    def ellipse(self, probability: float = 0.95) -> Ellipse:
        """Landing ellipse centred on the nominal landing point."""
        return covariance_ellipse(
            self.nominal.east, self.nominal.north, self.landing_covariance, probability
        )

    def share(self, c: Contribution, of: str = "apogee") -> float:
        """Fraction of the variance of ``of`` that ``c`` accounts for.

        ``of`` is ``apogee``, ``landing_distance``, or ``landing`` for the
        landing point in any direction.
        """
        attr = "landing_shift" if of == "landing" else of
        total = sum(getattr(k, attr) ** 2 for k in self.contributions)
        return getattr(c, attr) ** 2 / total if total > 0.0 else 0.0

    def ranked(self, of: str = "apogee") -> list[Contribution]:
        """Contributions, largest share of ``of`` first."""
        return sorted(self.contributions, key=lambda c: -self.share(c, of))


def _shifted(base: Sample, name: str, step: float, nominal_heading: float) -> Sample:
    """``base`` with one input moved by ``step`` (signed, in the input's units)."""
    if name == "tilt":
        tilt = base.tilt + step
        heading = nominal_heading
        if tilt < 0.0:
            tilt, heading = -tilt, (nominal_heading + 180.0) % 360.0
        return replace(base, tilt=tilt, heading=heading)
    if name == "wind_direction":
        return replace(base, wind_direction=(base.wind_direction + step) % 360.0)
    if name == "heading":
        return replace(base, heading=(base.heading + step) % 360.0)
    return replace(base, **{name: getattr(base, name) + step})


def error_budget(
    rocket: Rocket,
    site: LaunchSite | None = None,
    *,
    scatter: Scatter | None = None,
    workers: int | None = None,
    dt: float = 0.02,
    descent_dt: float = 0.25,
    airbrakes: bool = True,
) -> ErrorBudget:
    """Fly ±1σ of each input and return the linearised error budget.

    Args:
        rocket: The rocket as designed.
        site: Nominal launch conditions (default: 5 m vertical rail, calm).
        scatter: Input uncertainties (default: :class:`~apogee.montecarlo.Scatter`'s).
        workers: Worker processes (default: one per CPU, up to 8; 1 runs in
            this process).
        dt: 6-DOF time step [s].
        descent_dt: Time step under the parachutes [s].
        airbrakes: Fly the airbrakes of a rocket that has them.
    """
    site = site or LaunchSite()
    scatter = scatter or Scatter()
    nominal = Sample(
        run=0,
        wind_speed=site.wind.speed,
        wind_direction=site.wind.direction,
        tilt=site.tilt,
        heading=site.heading,
        dry_mass=1.0,
        thrust=1.0,
        drag=1.0,
        parachute_cd=1.0,
    )
    plan: list[tuple[str, float, float]] = []  # (input, step up, step down)
    jobs: list[Sample] = [nominal]
    for name, _ in INPUTS:
        sigma = float(getattr(scatter, name))
        up, down = sigma, -sigma
        if name == "wind_speed":
            down = -min(sigma, nominal.wind_speed)
        plan.append((name, up, down))
        if sigma == 0.0 or (name == "heading" and site.tilt == 0.0):
            continue
        jobs.append(_shifted(nominal, name, up, site.heading))
        jobs.append(_shifted(nominal, name, down, site.heading))
    # Same sensor-noise seed for every flight, so airbrake noise cancels in the differences.
    workers = workers or min(8, os.cpu_count() or 1)
    flown = [
        s
        for s, _, _ in _map(
            [(rocket, site, replace(j, run=1), dt, descent_dt, airbrakes, False) for j in jobs],
            workers,
        )
    ]
    base = flown[0]
    rest = iter(flown[1:])
    d0 = base.landing_distance
    unit = (base.east / d0, base.north / d0) if d0 > 1e-6 else (0.0, 0.0)
    contributions = []
    for (name, up, down), (_, label) in zip(plan, INPUTS, strict=True):
        sigma = float(getattr(scatter, name))
        if sigma == 0.0 or (name == "heading" and site.tilt == 0.0):
            contributions.append(Contribution(name, label, sigma, 0.0, 0.0, 0.0, 0.0))
            continue
        hi, lo = next(rest), next(rest)
        scale = sigma / (up - down)

        def diff(attr: str, hi: Sample = hi, lo: Sample = lo, scale: float = scale) -> float:
            return (float(getattr(hi, attr)) - float(getattr(lo, attr))) * scale

        de, dn = diff("east"), diff("north")
        contributions.append(
            Contribution(
                name,
                label,
                sigma,
                apogee=diff("apogee"),
                east=de,
                north=dn,
                landing_distance=de * unit[0] + dn * unit[1],
            )
        )
    return ErrorBudget(nominal=replace(base, run=0), contributions=tuple(contributions))


def budget_rows(budget: ErrorBudget) -> Sequence[list[str]]:
    """Report rows, largest apogee share first: input, ±1σ, apogee, share, landing, share."""
    rows = []
    for c in budget.ranked("apogee"):
        rows.append(
            [
                c.label,
                c.sigma_text,
                f"{c.apogee:+,.0f}",
                f"{100 * budget.share(c, 'apogee'):.0f}",
                f"{c.landing_shift:,.0f}",
                f"{100 * budget.share(c, 'landing'):.0f}",
            ]
        )
    return rows
