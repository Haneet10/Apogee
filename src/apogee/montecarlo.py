"""Monte Carlo dispersion: where the rocket might really land.

No rocket flies exactly as drawn. The wind gusts and veers, the rail is set up
a little off, the airframe comes out heavier than planned, one reload delivers
more impulse than the next. :func:`monte_carlo` flies the rocket many times
with each of those inputs drawn from a normal distribution (:class:`Scatter`)
and gathers the apogees and landing points into a :class:`Dispersion`::

    >>> from apogee import LaunchSite, Wind, load_rocket
    >>> from apogee.cli import example_path
    >>> kestrel = load_rocket(example_path("rocket.yaml"))
    >>> site = LaunchSite(wind=Wind(speed=4.0, direction=270))
    >>> d = monte_carlo(kestrel, site, runs=4, seed=7, workers=1, dt=0.05, descent_dt=0.5)
    >>> len(d.samples)
    4
    >>> e = d.ellipse(0.95)
    >>> bool(e.east > 1000)          # downwind of the pad
    True

Method
------
Every random draw is made up front from one seeded generator, so a seed always
gives the same flights whatever the number of worker processes. Multipliers
(mass, thrust, drag, parachute Cd) are clipped to 0.5-1.5 and the wind speed to
zero or more, so a wild draw cannot produce a nonsensical rocket.

The landing points are summarised by a confidence ellipse: for points with
covariance ``Σ``, the ellipse ``xᵀ Σ⁻¹ x = k²`` with ``k² = −2 ln(1 − p)``
(the chi-squared quantile with two degrees of freedom) holds a fraction ``p``
of a bivariate normal population. Its semi-axes are ``k √λ`` for the
eigenvalues ``λ`` of ``Σ``, along the eigenvectors.

The default scatter follows the stochastic 6-DOF study of Box, Bishop and Hunt,
"Stochastic six-degree-of-freedom flight simulator for passively controlled
high-power rockets", *J. Aerospace Engineering* 24(1), 2011, and the motor
impulse spread allowed by NFPA 1127 certification testing.
"""

from __future__ import annotations

import csv
import math
import os
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, TextIO

import numpy as np
from numpy.typing import NDArray

from apogee.environment import LaunchSite
from apogee.flight import Flight, simulate
from apogee.rocket import Rocket

__all__ = [
    "Dispersion",
    "Ellipse",
    "Sample",
    "Scatter",
    "Track",
    "confidence_ellipse",
    "covariance_ellipse",
    "fly_sample",
    "ground_track",
    "monte_carlo",
]

Vector = NDArray[np.float64]

Track = tuple[tuple[float, float, float], ...]
"""A thinned flight path: (east, north, up) points in metres from the pad."""

TRACK_POINTS = 40

_MULTIPLIER_RANGE = (0.5, 1.5)


@dataclass(frozen=True)
class Scatter:
    """One-standard-deviation uncertainty of each input.

    Attributes:
        wind_speed: Wind speed at 10 m [m/s].
        wind_direction: Direction the wind blows from [degrees].
        tilt: Rail angle from vertical, as set up on the pad [degrees].
        heading: Direction the rail leans [degrees].
        dry_mass: Airframe mass, as a fraction (0.02 is ±2 %).
        thrust: Motor total impulse, as a fraction.
        drag: Zero-lift drag coefficient, as a fraction.
        parachute_cd: Canopy drag coefficients, as a fraction.
        airbrake_cd: Drag coefficient of the airbrake panels, as a fraction
            (rockets without airbrakes ignore it). The flight computer is not
            told; it has to cope.
    """

    wind_speed: float = 1.0
    wind_direction: float = 15.0
    tilt: float = 0.5
    heading: float = 5.0
    dry_mass: float = 0.02
    thrust: float = 0.03
    drag: float = 0.05
    parachute_cd: float = 0.05
    airbrake_cd: float = 0.10

    def __post_init__(self) -> None:
        for f in fields(self):
            value = getattr(self, f.name)
            if not (value >= 0.0 and math.isfinite(value)):
                raise ValueError(f"scatter in {f.name} must be zero or more, got {value}")

    @classmethod
    def none(cls) -> Scatter:
        """No scatter at all: every run is the nominal flight."""
        return cls(**{f.name: 0.0 for f in fields(cls)})

    def describe(self, airbrakes: bool = False) -> str:
        """One line for reports, e.g. ``wind ±1 m/s, ±15°  ·  rail ±0.5°, ±5°  ·  mass ±2 %...``."""

        def pct(x: float) -> str:
            return f"±{100.0 * x:g} %"

        return (
            f"wind ±{self.wind_speed:g} m/s, ±{self.wind_direction:g}°  ·  "
            f"rail ±{self.tilt:g}°, ±{self.heading:g}°  ·  "
            f"mass {pct(self.dry_mass)}  ·  impulse {pct(self.thrust)}  ·  "
            f"drag {pct(self.drag)}  ·  parachute Cd {pct(self.parachute_cd)}"
            + (f"  ·  airbrake Cd {pct(self.airbrake_cd)}" if airbrakes else "")
        )


@dataclass(frozen=True)
class Sample:
    """The inputs of one Monte Carlo flight and what came of it.

    Inputs are absolute (wind speed [m/s], directions and angles [degrees]) or
    multipliers (``dry_mass``, ``thrust``, ``drag``, ``parachute_cd``). Results
    are in metres and metres per second; ``east`` and ``north`` are the
    landing point relative to the pad, ``apogee_east`` and ``apogee_north``
    where the rocket was at apogee.
    """

    run: int
    wind_speed: float
    wind_direction: float
    tilt: float
    heading: float
    dry_mass: float
    thrust: float
    drag: float
    parachute_cd: float
    airbrake_cd: float = 1.0
    apogee: float = math.nan
    max_speed: float = math.nan
    rail_exit_speed: float = math.nan
    east: float = math.nan
    north: float = math.nan
    landing_speed: float = math.nan
    apogee_east: float = math.nan
    apogee_north: float = math.nan
    flight_time: float = math.nan

    @property
    def apogee_drift(self) -> float:
        """How far downrange the rocket was at apogee [m] (weathercocking and wind)."""
        return math.hypot(self.apogee_east, self.apogee_north)

    @property
    def landing_distance(self) -> float:
        """Distance from the pad to the landing point [m]."""
        return math.hypot(self.east, self.north)


@dataclass(frozen=True)
class Ellipse:
    """A confidence ellipse on the ground.

    Attributes:
        east: Centre, east of the pad [m].
        north: Centre, north of the pad [m].
        semi_major: Half the long axis [m].
        semi_minor: Half the short axis [m].
        bearing: Compass bearing of the long axis, 0-180 [degrees].
        probability: Fraction of landings it is expected to hold.
    """

    east: float
    north: float
    semi_major: float
    semi_minor: float
    bearing: float
    probability: float

    def contains(self, east: Vector | float, north: Vector | float) -> NDArray[np.bool_]:
        """Whether points (east, north) [m] fall inside the ellipse."""
        theta = math.radians(self.bearing)
        major = np.array([math.sin(theta), math.cos(theta)])  # unit vector, (east, north)
        de = np.asarray(east, dtype=np.float64) - self.east
        dn = np.asarray(north, dtype=np.float64) - self.north
        along = de * major[0] + dn * major[1]
        across = -de * major[1] + dn * major[0]
        major_axis = max(self.semi_major, 1e-12)
        minor_axis = max(self.semi_minor, 1e-12)
        result: NDArray[np.bool_] = (along / major_axis) ** 2 + (across / minor_axis) ** 2 <= 1.0
        return result

    @property
    def area(self) -> float:
        """Area of the ellipse [m²]."""
        return math.pi * self.semi_major * self.semi_minor


def confidence_ellipse(east: Vector, north: Vector, probability: float = 0.95) -> Ellipse:
    """The ellipse expected to hold ``probability`` of a bivariate-normal scatter.

    >>> rng = np.random.default_rng(0)
    >>> e = confidence_ellipse(rng.normal(0, 30, 20000), rng.normal(0, 10, 20000), 0.95)
    >>> round(e.semi_major / e.semi_minor)    # the axes keep the 3:1 ratio of the spreads
    3
    >>> bool(2.40 < e.semi_major / 30 < 2.50)  # scaled by k = 2.448 for 95 %
    True
    >>> round(e.bearing)                                            # long axis east-west
    90
    """
    if not 0.0 < probability < 1.0:
        raise ValueError(f"probability must be between 0 and 1, got {probability}")
    east = np.asarray(east, dtype=np.float64)
    north = np.asarray(north, dtype=np.float64)
    if east.shape != north.shape:
        raise ValueError(
            f"east and north need the same number of points, got {east.size} and {north.size}"
        )
    if not (np.isfinite(east).all() and np.isfinite(north).all()):
        raise ValueError("landing points must be finite; drop flights that did not land first")
    if east.size < 3:
        raise ValueError("a confidence ellipse needs at least 3 points")
    cov = np.cov(np.vstack([east, north]))
    return covariance_ellipse(float(east.mean()), float(north.mean()), cov, probability)


def covariance_ellipse(
    east: float, north: float, cov: NDArray[np.float64], probability: float = 0.95
) -> Ellipse:
    """The ``probability`` ellipse of a bivariate normal with this centre and covariance.

    ``cov`` is the 2×2 covariance of (east, north) [m²], from landing points or
    from a linearised error budget (:mod:`apogee.budget`).

    >>> e = covariance_ellipse(0.0, 0.0, np.diag([900.0, 100.0]), 0.95)
    >>> round(e.semi_major, 1), round(e.semi_minor, 1), round(e.bearing)
    (73.4, 24.5, 90)
    """
    if not 0.0 < probability < 1.0:
        raise ValueError(f"probability must be between 0 and 1, got {probability}")
    cov = np.asarray(cov, dtype=np.float64)
    if cov.shape != (2, 2) or not np.isfinite(cov).all():
        raise ValueError(f"cov must be a finite 2×2 matrix, got shape {cov.shape}")
    values, vectors = np.linalg.eigh(0.5 * (cov + cov.T))  # ascending
    values = np.clip(values, 0.0, None)
    k = math.sqrt(-2.0 * math.log(1.0 - probability))
    major = vectors[:, 1]
    bearing = math.degrees(math.atan2(major[0], major[1])) % 180.0
    return Ellipse(
        east=east,
        north=north,
        semi_major=k * math.sqrt(values[1]),
        semi_minor=k * math.sqrt(values[0]),
        bearing=bearing,
        probability=probability,
    )


@dataclass(frozen=True)
class Dispersion:
    """The flights of a Monte Carlo run.

    Attributes:
        nominal: The flight with every input at its nominal value.
        samples: One entry per scattered flight, in run order.
        scatter: The uncertainties the inputs were drawn from.
        seed: Random seed; the same seed gives the same flights.
        tracks: Each flight's thinned path (:func:`ground_track`) by run
            number, 0 being the nominal flight.
        playbacks: Each flight as a viewer playback document by run number,
            when :func:`monte_carlo` was asked to keep them.
    """

    nominal: Sample
    samples: tuple[Sample, ...]
    scatter: Scatter
    seed: int
    tracks: dict[int, Track] = field(default_factory=dict, compare=False, repr=False)
    playbacks: dict[int, dict[str, Any]] = field(default_factory=dict, compare=False, repr=False)

    def _column(self, name: str) -> Vector:
        return np.array([getattr(s, name) for s in self.samples], dtype=np.float64)

    @property
    def apogee(self) -> Vector:
        """Apogee of every flight [m above the pad]."""
        return self._column("apogee")

    @property
    def east(self) -> Vector:
        """Landing point of every flight, east of the pad [m]."""
        return self._column("east")

    @property
    def north(self) -> Vector:
        """Landing point of every flight, north of the pad [m]."""
        return self._column("north")

    @property
    def landing_distance(self) -> Vector:
        """Distance from the pad of every landing [m]."""
        return np.hypot(self.east, self.north)

    @property
    def landed(self) -> NDArray[np.bool_]:
        """Which flights reached the ground within the simulated time."""
        return np.isfinite(self.east) & np.isfinite(self.north)

    def ellipse(self, probability: float = 0.95) -> Ellipse:
        """Confidence ellipse of the landing points (flights that landed)."""
        ok = self.landed
        return confidence_ellipse(self.east[ok], self.north[ok], probability)

    def radius(self, fraction: float = 0.95) -> float:
        """Radius around the pad that holds ``fraction`` of the landings [m].

        Flights that never landed are left out rather than turning the answer into NaN.
        """
        return float(np.quantile(self.landing_distance[self.landed], fraction))

    def write_csv(self, target: str | Path | TextIO) -> int:
        """Write one row per flight (inputs, then results); returns the row count."""
        names = [f.name for f in fields(Sample)]
        if isinstance(target, str | Path):
            with Path(target).open("w", newline="") as fh:
                return self._write(fh, names)
        return self._write(target, names)

    def _write(self, fh: TextIO, names: list[str]) -> int:
        w = csv.writer(fh)
        w.writerow(names)
        for s in self.samples:
            row = asdict(s)
            w.writerow([_fmt(row[n]) for n in names])
        return len(self.samples)


def _fmt(value: float | int) -> str:
    return str(value) if isinstance(value, int) else f"{value:.6g}"


def draw_samples(site: LaunchSite, scatter: Scatter, runs: int, seed: int) -> list[Sample]:
    """Draw the inputs of ``runs`` flights around ``site``'s nominal values."""
    if runs < 1:
        raise ValueError(f"runs must be at least 1, got {runs}")
    rng = np.random.default_rng(seed)
    z = rng.standard_normal((runs, 8))
    # Drawn from a separate stream so adding it left the other inputs unchanged.
    z_brake = np.random.default_rng([seed, 1]).standard_normal(runs)
    lo, hi = _MULTIPLIER_RANGE
    samples = []
    for i, row in enumerate(z):
        tilt = float(site.tilt + scatter.tilt * row[2])
        heading = float(site.heading + scatter.heading * row[3])
        if tilt < 0.0:  # leaning the other way
            tilt, heading = -tilt, heading + 180.0
        samples.append(
            Sample(
                run=i + 1,
                wind_speed=max(0.0, float(site.wind.speed + scatter.wind_speed * row[0])),
                wind_direction=float(site.wind.direction + scatter.wind_direction * row[1]) % 360.0,
                tilt=tilt,
                heading=heading % 360.0,
                dry_mass=float(np.clip(1.0 + scatter.dry_mass * row[4], lo, hi)),
                thrust=float(np.clip(1.0 + scatter.thrust * row[5], lo, hi)),
                drag=float(np.clip(1.0 + scatter.drag * row[6], lo, hi)),
                parachute_cd=float(np.clip(1.0 + scatter.parachute_cd * row[7], lo, hi)),
                airbrake_cd=float(np.clip(1.0 + scatter.airbrake_cd * z_brake[i], lo, hi)),
            )
        )
    return samples


_Job = tuple[Rocket, LaunchSite, Sample, float, float, bool, bool]
_Flown = tuple[Sample, Track, "dict[str, Any] | None"]


def ground_track(flight: Flight, points: int = TRACK_POINTS) -> Track:
    """The flight path thinned to about ``points`` points, evenly spaced along it.

    Spacing by distance travelled (not time) keeps the short, fast ascent as
    well resolved as the long drift under the parachutes. Apogee and the last
    point are always kept, so the track ends exactly at the landing.
    """
    if points < 2:
        raise ValueError(f"a track needs at least 2 points, got {points}")
    pos = flight.trajectory.position
    if len(pos) <= points:
        idx = np.arange(len(pos))
    else:
        step = np.linalg.norm(np.diff(pos, axis=0), axis=1)
        s = np.concatenate([[0.0], np.cumsum(step)])
        wanted = np.linspace(0.0, s[-1], points)
        idx = np.unique(np.searchsorted(s, wanted).clip(0, len(pos) - 1))
        top = int(np.argmax(pos[:, 2]))
        idx = np.unique(np.concatenate([idx, [top, len(pos) - 1]]).astype(np.intp))
    return tuple((float(p[0]), float(p[1]), float(p[2])) for p in pos[idx])


def fly_sample(
    rocket: Rocket,
    site: LaunchSite,
    s: Sample,
    *,
    dt: float = 0.02,
    descent_dt: float = 0.25,
    airbrakes: bool = True,
) -> Flight:
    """Fly one Monte Carlo draw again, exactly as :func:`monte_carlo` flew it.

    Every input comes from the sample and the sensor noise is seeded by its
    run number, so the result is the same flight that put this sample's dot on
    the landing map.
    """
    flown = rocket.perturbed(
        dry_mass=s.dry_mass,
        thrust=s.thrust,
        drag=s.drag,
        parachute_cd=s.parachute_cd,
        airbrake_cd=s.airbrake_cd,
    )
    # a layered profile keeps its shape, scaled and turned to this draw
    wind = site.wind.scaled(s.wind_speed, s.wind_direction)
    here = LaunchSite(
        rail_length=site.rail_length,
        tilt=s.tilt,
        heading=s.heading,
        altitude=site.altitude,
        wind=wind,
    )
    return simulate(flown, here, dt=dt, descent_dt=descent_dt, airbrakes=airbrakes, seed=s.run)


def _fly(args: _Job) -> _Flown:
    """Fly one sample (a top-level function so worker processes can run it)."""
    rocket, site, s, dt, descent_dt, airbrakes, keep_playback = args
    flight = fly_sample(rocket, site, s, dt=dt, descent_dt=descent_dt, airbrakes=airbrakes)
    landing = flight.landing
    top = flight.event("Apogee")
    a_east = a_north = math.nan
    if top is not None:
        a_east, a_north = float(top.position[0]), float(top.position[1])
    east = north = speed = math.nan
    if landing is not None:
        east, north = float(landing.position[0]), float(landing.position[1])
        speed = -float(landing.velocity[2])
    sample = Sample(
        **{
            **asdict(s),
            "apogee": flight.apogee,
            "max_speed": flight.max_speed[0],
            "rail_exit_speed": flight.rail_exit_speed,
            "east": east,
            "north": north,
            "landing_speed": speed,
            "apogee_east": a_east,
            "apogee_north": a_north,
            "flight_time": flight.flight_time,
        }
    )
    doc = None
    if keep_playback:
        from apogee.playback import playback  # playback imports the flight model; load late

        doc = playback(flight)
    return sample, ground_track(flight), doc


def monte_carlo(
    rocket: Rocket,
    site: LaunchSite | None = None,
    *,
    runs: int = 100,
    scatter: Scatter | None = None,
    seed: int = 1,
    workers: int | None = None,
    dt: float = 0.02,
    descent_dt: float = 0.25,
    progress: Callable[[int, int], None] | None = None,
    airbrakes: bool = True,
    playbacks: bool = False,
) -> Dispersion:
    """Fly ``rocket`` ``runs`` times with scattered inputs.

    Args:
        rocket: The rocket as designed.
        site: Nominal launch conditions (default: 5 m vertical rail, calm).
        runs: Number of scattered flights.
        scatter: Input uncertainties (default: :class:`Scatter`'s values).
        seed: Random seed.
        workers: Worker processes (default: one per CPU, up to 8; 1 runs in
            this process).
        dt: 6-DOF time step [s]. The default 0.02 s moves Kestrel's apogee by
            under 0.3 m against 0.01 s, far below the scatter.
        descent_dt: Time step under the parachutes [s].
        progress: Called as ``progress(done, total)`` after each flight.
        airbrakes: Fly the airbrakes of a rocket that has them (each run with
            its own sensor noise); ``False`` keeps them stowed.
        playbacks: Keep every flight as a viewer playback document
            (:attr:`Dispersion.playbacks`), about 100 kB of JSON each, so a
            landing on the map can be replayed in 3D.
    """
    site = site or LaunchSite()
    scatter = scatter or Scatter()
    samples = draw_samples(site, scatter, runs, seed)
    nominal_in = Sample(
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
    jobs = [(rocket, site, s, dt, descent_dt, airbrakes, playbacks) for s in [nominal_in, *samples]]
    workers = workers or min(8, os.cpu_count() or 1)
    results: list[Sample] = []
    tracks: dict[int, Track] = {}
    docs: dict[int, dict[str, Any]] = {}
    total = len(jobs)
    for i, (sample, track, doc) in enumerate(_map(jobs, workers), start=1):
        results.append(sample)
        tracks[sample.run] = track
        if doc is not None:
            docs[sample.run] = doc
        if progress is not None:
            progress(i, total)
    return Dispersion(
        nominal=results[0],
        samples=tuple(results[1:]),
        scatter=scatter,
        seed=seed,
        tracks=tracks,
        playbacks=docs,
    )


def _map(jobs: Sequence[_Job], workers: int) -> Iterator[_Flown]:
    if workers <= 1 or len(jobs) <= 2:
        yield from map(_fly, jobs)
        return
    with ProcessPoolExecutor(max_workers=workers) as pool:
        yield from pool.map(_fly, jobs, chunksize=max(1, len(jobs) // (4 * workers)))
