r"""Motor finder: fly every catalogue motor that fits a rocket and rank them.

:func:`pick_motors` checks each motor in a :class:`~apogee.motors.MotorCatalog`
against the rocket's motor mount (diameter and length, see
:meth:`~apogee.rocket.Rocket.motor_fit`), flies each one that fits through the
full 6-DOF simulation, and grades the flight against the usual pre-flight
checks::

    >>> from apogee import load_rocket
    >>> from apogee.cli import example_path
    >>> from apogee.motors import MotorCatalog
    >>> kestrel = load_rocket(example_path("rocket.yaml"))
    >>> result = pick_motors(kestrel, MotorCatalog.load(use_env=False).search("M1670"),
    ...                      dt=0.05, workers=1)
    >>> c, = result.candidates
    >>> c.name, round(c.apogee, -2), c.status
    ('Cesaroni M1670', 4900.0, 'ok')

Checks (each is ``ok``, ``warn`` or ``fail``):

* **Thrust-to-weight at liftoff**, average thrust over loaded weight. The NAR
  High Power Rocket Safety Code (rule 8, "Size") says the rocket may weigh at
  most one third of the motors' certified average thrust, so below 3 fails;
  below 5 warns, the usual advice for a clean departure in wind.
* **Rail-exit speed.** The fins need airflow to correct a gust as the rocket
  leaves the rail. NASA's Student Launch handbook requires at least 52 ft/s
  (15.8 m/s); below that warns.
* **Stability through the flight**, from :func:`apogee.stability.stability_history`:
  negative margin fails, under 1 calibre warns.
* **Mach range** of the drag model (:meth:`~apogee.aero.Aerodynamics.max_reliable_mach`).
* **Ceiling**: above an optional altitude limit (a launch waiver) fails.

Ranking: with a target apogee, closest first; otherwise highest first. Motors
that fail a check always go below the ones that do not.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field

from apogee.aero import Aerodynamics
from apogee.earth import G0
from apogee.environment import LaunchSite
from apogee.flight import Flight, FlightError, simulate
from apogee.motors import CatalogEntry
from apogee.rocket import MotorFit, Rocket
from apogee.stability import stability_history

__all__ = [
    "MIN_RAIL_EXIT_SPEED",
    "MIN_THRUST_TO_WEIGHT",
    "Candidate",
    "Check",
    "PickResult",
    "grade",
    "pick_motors",
]

#: NAR HPR Safety Code: liftoff weight at most one third of average thrust.
MIN_THRUST_TO_WEIGHT = 3.0
#: Recommended thrust-to-weight for a clean departure.
GOOD_THRUST_TO_WEIGHT = 5.0
#: NASA Student Launch minimum speed off the rail, 52 ft/s [m/s].
MIN_RAIL_EXIT_SPEED = 52 * 0.3048


@dataclass(frozen=True)
class Check:
    """One pre-flight check on a candidate motor."""

    name: str
    level: str  # "ok", "warn" or "fail"
    detail: str


@dataclass(frozen=True)
class Candidate:
    """A motor that fits, with the flight it gives.

    Attributes:
        entry: The catalogue entry.
        fit: How it sits in the mount (adapter or not).
        apogee: Apogee above the pad [m].
        time_to_apogee: [s].
        max_mach: Highest air-relative Mach number.
        max_g: Peak acceleration on the way up [g].
        rail_exit_speed: [m/s].
        thrust_to_weight: Average thrust over liftoff weight.
        liftoff_mass: [kg].
        min_margin: Lowest static margin in flight [cal].
        min_margin_time: When it occurs [s].
        rail_margin: Margin at rail exit [cal].
        landing_distance: Pad to touchdown [m] (``nan`` if it never landed).
        checks: The graded checks.
    """

    entry: CatalogEntry
    fit: MotorFit
    apogee: float
    time_to_apogee: float
    max_mach: float
    max_g: float
    rail_exit_speed: float
    thrust_to_weight: float
    liftoff_mass: float
    min_margin: float
    min_margin_time: float
    rail_margin: float
    landing_distance: float
    checks: tuple[Check, ...] = ()

    @property
    def name(self) -> str:
        """Display name, e.g. ``"Cesaroni M1670"``."""
        return self.entry.name

    @property
    def status(self) -> str:
        """The worst check: ``"fail"``, ``"warn"`` or ``"ok"``."""
        levels = {c.level for c in self.checks}
        return "fail" if "fail" in levels else "warn" if "warn" in levels else "ok"

    @property
    def problems(self) -> list[Check]:
        """Checks that did not pass."""
        return [c for c in self.checks if c.level != "ok"]


@dataclass(frozen=True)
class Rejected:
    """A motor that was not flown, and why."""

    entry: CatalogEntry
    reason: str


@dataclass(frozen=True)
class PickResult:
    """Everything :func:`pick_motors` found.

    Attributes:
        candidates: Flown motors, best first.
        rejected: Motors that do not fit (or were not flown), with the reason.
        target: The apogee aimed for [m], if any.
        ceiling: The altitude limit [m], if any.
    """

    candidates: tuple[Candidate, ...]
    rejected: tuple[Rejected, ...] = ()
    target: float | None = None
    ceiling: float | None = None
    site: LaunchSite = field(default_factory=LaunchSite)

    @property
    def best(self) -> Candidate | None:
        """The top-ranked motor that passes every check, if any."""
        return next((c for c in self.candidates if c.status == "ok"), None)


_Job = tuple[Rocket, CatalogEntry, MotorFit, LaunchSite, float, float | None, float]


def _grade(
    rocket: Rocket,
    entry: CatalogEntry,
    fit: MotorFit,
    site: LaunchSite,
    dt: float,
    ceiling: float | None,
    mach_limit: float,
) -> Candidate:
    flown = rocket.with_motor(entry.motor)
    flight = simulate(flown, site, dt=dt, descent_dt=0.25, airbrakes=False)
    return grade(flown, entry, fit, site, flight, ceiling=ceiling, mach_limit=mach_limit)


def grade(
    flown: Rocket,
    entry: CatalogEntry,
    fit: MotorFit,
    site: LaunchSite,
    flight: Flight,
    *,
    ceiling: float | None = None,
    mach_limit: float | None = None,
) -> Candidate:
    """Grade a flight already flown on ``entry`` against the pre-flight checks.

    Args:
        flown: The rocket carrying the motor (``rocket.with_motor(entry.motor)``).
        entry: The motor's catalogue entry.
        fit: How it sits in the mount.
        site: Where it flew (for the rail length in the advice).
        flight: Its passive flight.
        ceiling: Altitude limit [m], if any.
        mach_limit: Highest Mach the drag model is trusted to (default: from
            :meth:`~apogee.aero.Aerodynamics.max_reliable_mach`).
    """
    if mach_limit is None:
        mach_limit = Aerodynamics(flown).max_reliable_mach()
    stab = stability_history(flight)
    low = stab.minimum
    mass = flown.mass_properties(0.0).mass
    motor = entry.motor
    t2w = motor.average_thrust / (mass * G0)
    checks: list[Check] = []

    if t2w < MIN_THRUST_TO_WEIGHT:
        checks.append(
            Check(
                "thrust-to-weight",
                "fail",
                f"average thrust is {t2w:.1f}× the liftoff weight; the NAR HPR Safety "
                f"Code needs at least {MIN_THRUST_TO_WEIGHT:.0f}×",
            )
        )
    elif t2w < GOOD_THRUST_TO_WEIGHT:
        checks.append(
            Check(
                "thrust-to-weight",
                "warn",
                f"average thrust is {t2w:.1f}× the liftoff weight; "
                f"{GOOD_THRUST_TO_WEIGHT:.0f}× or more leaves the rail cleanly",
            )
        )
    else:
        checks.append(Check("thrust-to-weight", "ok", f"{t2w:.1f}×"))

    v = flight.rail_exit_speed
    if v < MIN_RAIL_EXIT_SPEED:
        checks.append(
            Check(
                "rail exit",
                "warn",
                f"{v:.1f} m/s off a {site.rail_length:g} m rail; aim for at least "
                f"{MIN_RAIL_EXIT_SPEED:.1f} m/s (a longer rail or a punchier motor)",
            )
        )
    else:
        checks.append(Check("rail exit", "ok", f"{v:.1f} m/s"))

    word, notes = stab.verdict()
    if word == "unstable":
        checks.append(Check("stability", "fail", notes[0]))
    elif word == "marginal":
        checks.append(Check("stability", "warn", notes[0]))
    elif word == "overstable":
        checks.append(Check("stability", "ok", notes[0]))
    else:
        checks.append(Check("stability", "ok", f"at least {low.margin:.2f} cal"))

    if flight.max_mach > mach_limit:
        checks.append(
            Check(
                "Mach",
                "warn",
                f"reaches Mach {flight.max_mach:.2f}; the drag model is reliable to "
                f"Mach {mach_limit:.1f} for this nose shape",
            )
        )
    if ceiling is not None and flight.apogee > ceiling:
        checks.append(
            Check(
                "ceiling",
                "fail",
                f"apogee {flight.apogee:,.0f} m is above the {ceiling:,.0f} m limit",
            )
        )
    if fit.adapter:
        checks.append(Check("adapter", "ok", fit.reason))

    landing = flight.landing
    return Candidate(
        entry=entry,
        fit=fit,
        apogee=flight.apogee,
        time_to_apogee=flight.time_to_apogee,
        max_mach=flight.max_mach,
        max_g=flight.max_acceleration[0] / G0,
        rail_exit_speed=v,
        thrust_to_weight=t2w,
        liftoff_mass=mass,
        min_margin=low.margin,
        min_margin_time=low.t,
        rail_margin=stab.rail_exit_margin,
        landing_distance=flight.landing_distance if landing is not None else math.nan,
        checks=tuple(checks),
    )


def _fly(job: _Job) -> Candidate | Rejected:
    """Fly one motor (top-level so worker processes can run it)."""
    rocket, entry, fit, site, dt, ceiling, mach_limit = job
    try:
        return _grade(rocket, entry, fit, site, dt, ceiling, mach_limit)
    except (FlightError, ValueError) as exc:
        return Rejected(entry, f"did not fly: {exc}")


def _map(jobs: Sequence[_Job], workers: int) -> Iterator[Candidate | Rejected]:
    if workers <= 1 or len(jobs) <= 1:
        yield from map(_fly, jobs)
        return
    with ProcessPoolExecutor(max_workers=workers) as pool:
        yield from pool.map(_fly, jobs)


def pick_motors(
    rocket: Rocket,
    motors: Iterable[CatalogEntry],
    site: LaunchSite | None = None,
    *,
    target: float | None = None,
    ceiling: float | None = None,
    adapters: bool = False,
    dt: float = 0.02,
    workers: int | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> PickResult:
    """Fly each motor that fits ``rocket`` and rank the results.

    Args:
        rocket: The rocket; its own motor is ignored.
        motors: Catalogue entries to try (e.g. ``MotorCatalog.load().search(...)``).
        site: Rail, pad altitude and wind (default: 5 m vertical rail, calm).
        target: Apogee to aim for [m]; ranks by closeness when given.
        ceiling: Altitude limit [m]; motors that go higher fail.
        adapters: Also fly motors narrower than the mount, in an adapter.
        dt: 6-DOF time step [s]; 0.02 s is within a metre of 0.01 s.
        workers: Worker processes (default: one per CPU, up to 8).
        progress: Called as ``progress(done, total)`` after each flight.
    """
    site = site or LaunchSite()
    if rocket.airbrakes is not None:
        rocket = rocket.with_target(None)
    mach_limit = Aerodynamics(rocket).max_reliable_mach()
    jobs: list[_Job] = []
    rejected: list[Rejected] = []
    for entry in motors:
        fit = rocket.motor_fit(entry.motor)
        if not fit.fits:
            rejected.append(Rejected(entry, fit.reason))
        elif fit.adapter and not adapters:
            rejected.append(Rejected(entry, f"{fit.reason} (add --adapters to fly it)"))
        else:
            jobs.append((rocket, entry, fit, site, dt, ceiling, mach_limit))

    workers = workers or min(8, os.cpu_count() or 1)
    flown: list[Candidate] = []
    for i, result in enumerate(_map(jobs, workers), start=1):
        if isinstance(result, Rejected):
            rejected.append(result)
        else:
            flown.append(result)
        if progress is not None:
            progress(i, len(jobs))

    def rank(c: Candidate) -> tuple[int, float]:
        failed = 1 if c.status == "fail" else 0
        if target is not None:
            return failed, abs(c.apogee - target)
        return failed, -c.apogee

    flown.sort(key=rank)
    return PickResult(tuple(flown), tuple(rejected), target, ceiling, site)
