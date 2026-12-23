r"""Design space: fly a rocket over a grid of motors, winds and target apogees.

The browser viewer cannot run the 6-DOF solver, so its design panel re-flies a
rocket by switching between flights computed ahead of time. :func:`explore`
flies every combination of

* **motor**: catalogue entries that fit the rocket's mount,
* **wind**: speeds 10 m above the pad, all from one direction,
* **target**: apogees for the airbrakes to aim for, plus ``None`` (stowed),

writes each flight as a playback file and returns a manifest that lists them
with their headline numbers and the motor-finder checks (see
:mod:`apogee.pick`)::

    apogee explore examples/kestrel-airbrakes.yaml --winds 0 4 8 \
        --targets 3000 4000 --out viewer/flights/designs

The manifest (``designs.json`` in that folder) is a JSON document::

    {"format": "apogee-designs", "version": 1,
     "rocket": "Kestrel AB", "airbrakes": true,
     "site": {...}, "winds": [0, 4, 8], "targets": [null, 3000, 4000],
     "default": {"motor": "cesaroni-m1670", "wind": 4, "target": 4000},
     "motors": [{"key": "cesaroni-m1670", "name": "Cesaroni M1670",
                 "impulse": 6026.1, "curve": [[t, F], ...], ...}],
     "runs": [{"motor": "cesaroni-m1670", "wind": 4, "target": 4000,
               "file": "cesaroni-m1670-w4-t4000.json", "apogee": 4000.3,
               "passive_apogee": 4794.9, "miss": 0.3, "status": "ok",
               "checks": [...], ...}]}

Each passive flight is flown once per motor and wind and shared by that
cell's airbrake runs for their "if flown passively" apogee. Flights run in
worker processes, so a grid of 75 takes about a minute on four cores.
"""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np

from apogee import __version__
from apogee.earth import G0
from apogee.environment import LaunchSite, Wind
from apogee.flight import Flight, simulate
from apogee.motors import CatalogEntry
from apogee.pick import grade
from apogee.playback import playback
from apogee.rocket import Rocket

__all__ = ["FORMAT", "VERSION", "DesignSpace", "explore", "motor_key", "run_file"]

#: Identifies a design-space manifest.
FORMAT = "apogee-designs"
#: Bumped when the layout changes in a way old viewers cannot read.
VERSION = 1
#: Points kept from each thrust curve for the viewer's sparkline.
CURVE_POINTS = 48


def motor_key(entry: CatalogEntry) -> str:
    """A file-safe key for a motor, e.g. ``"cesaroni-m1670"``.

    >>> from apogee.motors import MotorCatalog
    >>> motor_key(MotorCatalog.load(use_env=False).get("L2200G"))
    'aerotech-l2200g'
    """
    return re.sub(r"[^a-z0-9]+", "-", entry.name.lower()).strip("-")


def _wind_text(wind: float) -> str:
    return f"{wind:g}".replace(".", "p")


def run_file(motor: str, wind: float, target: float | None) -> str:
    """The playback file name for one combination.

    >>> run_file("cesaroni-m1670", 4.0, None), run_file("cesaroni-m1670", 2.5, 4400.0)
    ('cesaroni-m1670-w4-passive.json', 'cesaroni-m1670-w2p5-t4400.json')
    """
    tail = "passive" if target is None else f"t{target:.0f}"
    return f"{motor}-w{_wind_text(wind)}-{tail}.json"


@dataclass(frozen=True)
class _Job:
    rocket: Rocket
    entry: CatalogEntry
    site: LaunchSite
    wind: float
    target: float | None
    dt: float


@dataclass
class _Flown:
    job: _Job
    doc: dict[str, Any]
    numbers: dict[str, Any]
    checks: list[list[str]]
    status: str


def _numbers(flight: Flight) -> dict[str, Any]:
    """The headline figures the viewer lists for a run."""
    landing = flight.landing
    accel, _ = flight.max_acceleration
    return {
        "apogee": round(flight.apogee, 1),
        "time_to_apogee": round(flight.time_to_apogee, 2),
        "max_mach": round(flight.max_mach, 3),
        "max_g": round(accel / G0, 2),
        "rail_exit_speed": round(flight.rail_exit_speed, 2),
        "landing_distance": None if landing is None else round(flight.landing_distance, 1),
        "landing_bearing": None if landing is None else round(flight.landing_bearing, 1),
        "flight_time": round(flight.flight_time, 1),
    }


def _fly(job: _Job) -> _Flown:
    """Fly one combination (top-level so worker processes can run it)."""
    rocket = job.rocket.with_motor(job.entry.motor)
    if rocket.airbrakes is not None:
        rocket = rocket.with_target(job.target)
    flight = simulate(rocket, job.site, dt=job.dt, airbrakes=job.target is not None)
    checks: list[list[str]] = []
    status = "ok"
    if job.target is None:
        fit = job.rocket.motor_fit(job.entry.motor)
        c = grade(rocket, job.entry, fit, job.site, flight)
        checks = [[k.name, k.level, k.detail] for k in c.problems]
        status = c.status
    return _Flown(job, playback(flight), _numbers(flight), checks, status)


def _curve(entry: CatalogEntry) -> list[list[float]]:
    """The thrust curve resampled to :data:`CURVE_POINTS` points from ignition to burnout."""
    m = entry.motor
    t = np.linspace(0.0, float(m.time[-1]), CURVE_POINTS)
    return [[round(float(x), 3), round(m.thrust_at(float(x)), 1)] for x in t]


def _motor_json(entry: CatalogEntry) -> dict[str, Any]:
    m = entry.motor
    return {
        "key": motor_key(entry),
        "name": entry.name,
        "maker": entry.maker,
        "designation": m.designation,
        "class": m.impulse_class,
        "impulse": round(m.total_impulse, 1),
        "average_thrust": round(m.average_thrust, 1),
        "peak_thrust": round(m.peak_thrust, 1),
        "burn_time": round(m.burn_time, 3),
        "diameter": round(m.diameter * 1000, 1),
        "length": round(m.length * 1000, 1),
        "loaded_mass": round(m.loaded_mass, 3),
        "curve": _curve(entry),
    }


@dataclass(frozen=True)
class DesignSpace:
    """What :func:`explore` flew.

    Attributes:
        manifest: The ``designs.json`` document.
        files: Playback documents keyed by file name.
    """

    manifest: dict[str, Any]
    files: dict[str, dict[str, Any]]

    def write(self, folder: str | Path) -> Path:
        """Write the manifest and every playback file into ``folder``; returns the manifest path."""
        out = Path(folder)
        out.mkdir(parents=True, exist_ok=True)
        for name, doc in self.files.items():
            (out / name).write_text(
                json.dumps(doc, separators=(",", ":"), allow_nan=False), encoding="utf-8"
            )
        path = out / "designs.json"
        path.write_text(
            json.dumps(self.manifest, separators=(",", ":"), allow_nan=False), encoding="utf-8"
        )
        return path


def _map(fn: Callable[[_Job], _Flown], jobs: Sequence[_Job], workers: int) -> list[_Flown]:
    if workers <= 1 or len(jobs) <= 1:
        return [fn(j) for j in jobs]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fn, jobs))


def explore(
    rocket: Rocket,
    motors: Iterable[CatalogEntry],
    winds: Sequence[float],
    targets: Sequence[float] = (),
    *,
    site: LaunchSite | None = None,
    wind_from: float = 270.0,
    default: tuple[str, float, float | None] | None = None,
    dt: float = 0.01,
    workers: int | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> DesignSpace:
    """Fly ``rocket`` on every motor, wind and target and collect the results.

    Args:
        rocket: The rocket; its own motor is ignored. Targets need airbrakes.
        motors: Catalogue entries to fly; each must fit the mount (no adapters).
        winds: Wind speeds 10 m above the pad [m/s].
        targets: Apogees for the airbrakes [m]; a passive flight is always flown too.
        site: Rail, tilt and pad height (its wind is replaced by each grid wind).
        wind_from: Compass bearing every grid wind blows from [deg].
        default: ``(motor key, wind, target)`` the viewer opens on (default:
            the rocket's own motor if it is in the grid, the middle wind and
            the highest target).
        dt: 6-DOF time step [s].
        workers: Worker processes (default: one per CPU, up to 8).
        progress: Called as ``progress(done, total)`` after each phase.

    Raises:
        ValueError: If the grid is empty, a motor does not fit, a wind is
            negative, or targets are given for a rocket without airbrakes.
    """
    entries = list(motors)
    winds = sorted({float(w) for w in winds})
    goals = sorted({float(t) for t in targets})
    if not entries:
        raise ValueError("no motors to fly")
    if not winds:
        raise ValueError("no winds to fly in")
    if any(not math.isfinite(w) or w < 0 for w in winds):
        raise ValueError("wind speeds must be zero or more")
    if goals and rocket.airbrakes is None:
        raise ValueError(f"{rocket.name} has no airbrakes, so it cannot aim for a target")
    if any(not math.isfinite(t) or t <= 0 for t in goals):
        raise ValueError("target apogees must be above the pad")
    for e in entries:
        fit = rocket.motor_fit(e.motor)
        if not fit.fits or fit.adapter:
            raise ValueError(f"{e.name} does not fit {rocket.name}: {fit.reason}")
    keys = [motor_key(e) for e in entries]
    if len(set(keys)) != len(keys):
        raise ValueError("two motors share a name; give each one once")

    base = site or LaunchSite()
    sites = {w: replace(base, wind=Wind(speed=w, direction=wind_from)) for w in winds}
    workers = workers or min(8, os.cpu_count() or 1)

    passive_jobs = [_Job(rocket, e, sites[w], w, None, dt) for e in entries for w in winds]
    braked_jobs = [
        _Job(rocket, e, sites[w], w, t, dt) for e in entries for w in winds for t in goals
    ]
    total = len(passive_jobs) + len(braked_jobs)
    flown = _map(_fly, passive_jobs, workers)
    if progress is not None:
        progress(len(flown), total)
    flown += _map(_fly, braked_jobs, workers)
    if progress is not None:
        progress(len(flown), total)

    by_cell = {(motor_key(f.job.entry), f.job.wind): f for f in flown if f.job.target is None}
    files: dict[str, dict[str, Any]] = {}
    runs: list[dict[str, Any]] = []
    for f in flown:
        key = motor_key(f.job.entry)
        cell = by_cell[(key, f.job.wind)]
        passive_apogee = cell.numbers["apogee"]
        if f.doc.get("airbrakes") is not None:
            f.doc["airbrakes"]["passive_apogee"] = passive_apogee
        name = run_file(key, f.job.wind, f.job.target)
        files[name] = f.doc
        miss = None if f.job.target is None else round(f.numbers["apogee"] - f.job.target, 1)
        runs.append(
            {
                "motor": key,
                "wind": f.job.wind,
                "target": f.job.target,
                "file": name,
                **f.numbers,
                "passive_apogee": passive_apogee,
                "miss": miss,
                "status": cell.status,
                "checks": cell.checks,
            }
        )
    runs.sort(key=lambda r: (keys.index(r["motor"]), r["wind"], r["target"] or 0.0))

    if default is None:
        own = rocket.motor
        mine = next(
            (
                k
                for k, e in zip(keys, entries, strict=True)
                if own is not None and e.motor.designation == own.designation
            ),
            keys[0],
        )
        default = (mine, winds[len(winds) // 2], goals[-1] if goals else None)
    if not any(
        r["motor"] == default[0] and r["wind"] == default[1] and r["target"] == default[2]
        for r in runs
    ):
        raise ValueError(f"the default {default} is not in the grid")

    manifest = {
        "format": FORMAT,
        "version": VERSION,
        "apogee": __version__,
        "rocket": rocket.name,
        "airbrakes": rocket.airbrakes is not None,
        "site": {
            "rail_length": base.rail_length,
            "tilt": base.tilt,
            "heading": base.heading,
            "altitude": base.altitude,
            "wind_from": wind_from,
        },
        "dt": dt,
        "winds": winds,
        "targets": [None, *goals],
        "default": {"motor": default[0], "wind": default[1], "target": default[2]},
        "motors": [_motor_json(e) for e in entries],
        "runs": runs,
    }
    return DesignSpace(manifest, files)
