r"""The landing-zone map: sigma ellipses, a landing-probability grid and the field.

A Monte Carlo run (:func:`apogee.montecarlo.monte_carlo`) gives a cloud of
landing points. This module turns that cloud into what a range safety officer
and a recovery team look at:

* **Sigma ellipses.** For a bivariate normal scatter the ellipse at ``k``
  standard deviations (Mahalanobis radius ``k``) holds a fraction
  ``p = 1 − exp(−k²/2)`` of the landings: 39.3 % at 1σ, 86.5 % at 2σ and
  98.9 % at 3σ. Note these are not the 68/95/99.7 % of one dimension.
  (See e.g. Wang, Kahn & Blom, "Confidence ellipses", or any text on the
  chi-squared distribution with two degrees of freedom.)
* **Landing-probability grid.** A Gaussian kernel density estimate of the
  landings, with the bandwidth matrix ``H = n^(−1/3) Σ`` (Scott's rule in two
  dimensions; D. W. Scott, *Multivariate Density Estimation*, 2nd ed., 2015,
  §6.3), integrated over square cells so each cell holds the probability of a
  landing inside it. Unlike a histogram it gives a smooth map from a few
  hundred runs.
* **Field check.** The recovery field as a polygon in metres east and north of
  the pad. Every landing gets a signed distance to the boundary (positive
  inside); the check reports how many land inside, the distance that 95 % of
  landings keep from the boundary, and whether the 3σ ellipse fits.

Everything is in local metres (east, north) from the pad, the frame the
simulator flies in::

    >>> import numpy as np
    >>> rng = np.random.default_rng(3)
    >>> east, north = rng.normal(800, 120, 400), rng.normal(0, 40, 400)
    >>> [round(e.probability, 3) for e in sigma_ellipses(east, north)]
    [0.393, 0.865, 0.989]
    >>> field = Field([(-500, -500), (1500, -500), (1500, 500), (-500, 500)])
    >>> check = field.check(east, north)
    >>> check.inside_fraction, check.fits_3_sigma
    (1.0, True)
    >>> grid = landing_grid(east, north)
    >>> bool(0.95 < grid.p.sum() <= 1.0)
    True
"""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from apogee.montecarlo import Dispersion, Ellipse, confidence_ellipse

__all__ = [
    "Field",
    "FieldCheck",
    "FieldFileError",
    "LandingGrid",
    "dispersion_map",
    "landing_grid",
    "load_field",
    "sigma_ellipses",
    "sigma_probability",
]

Vector = NDArray[np.float64]

MAP_FORMAT = "apogee-dispersion"
MAP_VERSION = 2


def sigma_probability(k: float) -> float:
    """Fraction of a 2-D normal scatter inside the ``k``-sigma ellipse.

    >>> [round(sigma_probability(k), 4) for k in (1, 2, 3)]
    [0.3935, 0.8647, 0.9889]
    """
    return 1.0 - math.exp(-0.5 * k * k)


def sigma_ellipses(
    east: Vector, north: Vector, sigmas: Sequence[float] = (1, 2, 3)
) -> list[Ellipse]:
    """The 1σ, 2σ and 3σ landing ellipses (see the module notes on their probabilities)."""
    return [confidence_ellipse(east, north, sigma_probability(k)) for k in sigmas]


def ellipse_outline(e: Ellipse, points: int = 72) -> Vector:
    """``points`` × 2 array of (east, north) around an ellipse's edge."""
    a = np.linspace(0.0, 2.0 * math.pi, points, endpoint=False)
    theta = math.radians(e.bearing)
    major = np.array([math.sin(theta), math.cos(theta)])
    minor = np.array([-major[1], major[0]])
    centre = np.array([e.east, e.north])
    out: Vector = (
        centre
        + np.outer(e.semi_major * np.cos(a), major)
        + np.outer(e.semi_minor * np.sin(a), minor)
    )
    return out


# --- Landing-probability grid ------------------------------------------------


@dataclass(frozen=True)
class LandingGrid:
    """Probability of landing in each square cell.

    Attributes:
        east0: East edge of the first column [m].
        north0: South edge of the first row [m].
        cell: Cell size [m].
        p: Probability per cell, shape ``(rows, columns)``; row 0 is the
            southernmost. Sums to the probability of landing on the grid.
    """

    east0: float
    north0: float
    cell: float
    p: Vector

    @property
    def shape(self) -> tuple[int, int]:
        """``(rows, columns)`` of the grid."""
        rows, cols = self.p.shape
        return int(rows), int(cols)

    def at(self, east: float, north: float) -> float:
        """Probability of the cell holding (east, north); 0 off the grid."""
        j = math.floor((east - self.east0) / self.cell)
        i = math.floor((north - self.north0) / self.cell)
        rows, cols = self.shape
        if 0 <= i < rows and 0 <= j < cols:
            return float(self.p[i, j])
        return 0.0


def _nice(x: float) -> float:
    p = 10.0 ** math.floor(math.log10(x))
    m = x / p
    return (1.0 if m < 1.5 else 2.0 if m < 3.5 else 5.0 if m < 7.5 else 10.0) * p


def landing_grid(
    east: Vector, north: Vector, *, cells: int = 48, cell: float | None = None
) -> LandingGrid:
    """Kernel density of the landings, as probability per grid cell.

    Args:
        east: Landing points east of the pad [m] (at least 3, all finite).
        north: Landing points north of the pad [m].
        cells: About how many cells span the longer side when ``cell`` is not
            given; the size is rounded to 1, 2 or 5 × 10ⁿ metres.
        cell: Cell size [m], overriding ``cells``.
    """
    east = np.asarray(east, dtype=np.float64)
    north = np.asarray(north, dtype=np.float64)
    n = east.size
    if n < 3:
        raise ValueError("a landing grid needs at least 3 landings")
    pts = np.column_stack([east, north])
    cov = np.cov(pts.T) * n ** (-1.0 / 3.0)
    # a scatter that is a line (or a point) still gets a round kernel of some size
    spread = float(np.sqrt(max(np.trace(np.cov(pts.T)), 0.0)))
    floor = max(1.0, 0.02 * spread) ** 2
    cov = cov + np.eye(2) * floor
    inv = np.linalg.inv(cov)
    norm = 1.0 / (2.0 * math.pi * math.sqrt(float(np.linalg.det(cov))))

    pad = 3.5 * np.sqrt(np.diag(cov))
    lo = pts.min(axis=0) - pad
    hi = pts.max(axis=0) + pad
    size = cell if cell is not None else _nice(float((hi - lo).max()) / cells)
    if size <= 0.0 or not math.isfinite(size):
        raise ValueError(f"cell size must be a positive number of metres, got {size}")
    lo = np.floor(lo / size) * size
    hi = np.ceil(hi / size) * size
    cols = max(1, round((hi[0] - lo[0]) / size))
    rows = max(1, round((hi[1] - lo[1]) / size))
    if rows * cols > 250_000:
        raise ValueError(f"{cols} × {rows} cells is too fine a grid; use a larger cell size")

    # density at 3 × 3 points inside each cell (Simpson-like midpoint rule)
    sub = (np.arange(3) + 0.5) / 3.0
    xs = lo[0] + (np.arange(cols)[:, None] + sub[None, :]).ravel() * size
    ys = lo[1] + (np.arange(rows)[:, None] + sub[None, :]).ravel() * size
    gx, gy = np.meshgrid(xs, ys)
    density = np.zeros_like(gx)
    for e0, n0 in pts:
        dx, dy = gx - e0, gy - n0
        quad = inv[0, 0] * dx * dx + 2 * inv[0, 1] * dx * dy + inv[1, 1] * dy * dy
        density += np.exp(-0.5 * quad)
    density *= norm / n
    p = density.reshape(rows, 3, cols, 3).mean(axis=(1, 3)) * size * size
    return LandingGrid(east0=float(lo[0]), north0=float(lo[1]), cell=float(size), p=p)


# --- Recovery field ------------------------------------------------------------


class FieldFileError(ValueError):
    """A field boundary file that cannot be read, with what to fix."""


@dataclass(frozen=True)
class FieldCheck:
    """How a set of landings sits in the recovery field.

    Attributes:
        inside_fraction: Share of landings inside the boundary.
        distance_95: 95 % of landings are at least this far inside the
            boundary [m]; negative means more than 5 % land outside.
        closest: Signed distance of the worst landing [m].
        fits_3_sigma: The whole 3σ ellipse lies inside the field.
        pad_inside: The pad itself is inside the boundary.
        distances: Signed distance of every landing (positive inside) [m].
    """

    inside_fraction: float
    distance_95: float
    closest: float
    fits_3_sigma: bool
    pad_inside: bool
    distances: Vector


@dataclass(frozen=True)
class Field:
    """A recovery field: a simple polygon in metres east and north of the pad."""

    points: tuple[tuple[float, float], ...]
    name: str = "Field"

    def __init__(self, points: Sequence[Sequence[float]], name: str = "Field") -> None:
        pts = tuple((float(p[0]), float(p[1])) for p in points)
        if len(pts) > 3 and pts[0] == pts[-1]:
            pts = pts[:-1]  # a closed ring repeats its first point
        if len(pts) < 3:
            raise ValueError(f"a field boundary needs at least 3 corners, got {len(pts)}")
        if not all(math.isfinite(c) for p in pts for c in p):
            raise ValueError("field corners must be finite numbers")
        object.__setattr__(self, "points", pts)
        object.__setattr__(self, "name", name)
        if self.area < 1.0:
            raise ValueError("the field boundary encloses no area; check the corner order")

    @property
    def _xy(self) -> Vector:
        return np.array(self.points, dtype=np.float64)

    @property
    def area(self) -> float:
        """Area enclosed [m²] (shoelace formula)."""
        x, y = self._xy.T
        return float(abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2.0)

    def contains(self, east: Vector | float, north: Vector | float) -> NDArray[np.bool_]:
        """Even-odd (ray casting) point-in-polygon test."""
        px = np.atleast_1d(np.asarray(east, dtype=np.float64))
        py = np.atleast_1d(np.asarray(north, dtype=np.float64))
        x, y = self._xy.T
        x2, y2 = np.roll(x, -1), np.roll(y, -1)
        inside = np.zeros(px.shape, dtype=bool)
        for xa, ya, xb, yb in zip(x, y, x2, y2, strict=True):
            crosses = (ya > py) != (yb > py)
            with np.errstate(divide="ignore", invalid="ignore"):
                xi = xa + (py - ya) * (xb - xa) / (yb - ya)
            inside ^= crosses & (px < xi)
        return inside

    def distance(self, east: Vector | float, north: Vector | float) -> Vector:
        """Signed distance to the boundary [m]: positive inside, negative outside."""
        px = np.atleast_1d(np.asarray(east, dtype=np.float64))
        py = np.atleast_1d(np.asarray(north, dtype=np.float64))
        x, y = self._xy.T
        x2, y2 = np.roll(x, -1), np.roll(y, -1)
        best = np.full(px.shape, np.inf)
        for xa, ya, xb, yb in zip(x, y, x2, y2, strict=True):
            dx, dy = xb - xa, yb - ya
            length2 = dx * dx + dy * dy
            t = np.clip(((px - xa) * dx + (py - ya) * dy) / length2, 0.0, 1.0)
            d = np.hypot(px - (xa + t * dx), py - (ya + t * dy))
            best = np.minimum(best, d)
        out: Vector = np.where(self.contains(px, py), best, -best)
        return out

    def check(self, east: Vector, north: Vector) -> FieldCheck:
        """Where the landings (east, north) [m] fall relative to the boundary."""
        east = np.asarray(east, dtype=np.float64)
        north = np.asarray(north, dtype=np.float64)
        d = self.distance(east, north)
        three = confidence_ellipse(east, north, sigma_probability(3))
        rim = ellipse_outline(three, 120)
        return FieldCheck(
            inside_fraction=float(np.mean(d >= 0.0)),
            distance_95=float(np.quantile(d, 0.05)),
            closest=float(d.min()),
            fits_3_sigma=bool(self.contains(rim[:, 0], rim[:, 1]).all()),
            pad_inside=bool(self.contains(0.0, 0.0)[0]),
            distances=d,
        )


def load_field(path: str | Path) -> Field:
    """Read a field boundary: corners in metres east and north of the pad.

    Two formats are accepted:

    * CSV with an ``east, north`` header (units after an underscore are fine,
      ``#`` starts a comment), one corner per row;
    * JSON, either ``{"name": "...", "boundary": [[east, north], ...]}`` or a
      bare list of corners.

    Raises:
        FieldFileError: if the file cannot be read or has too few corners.
    """
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise FieldFileError(f"cannot read field file {p}: {exc.strerror or exc}") from exc
    name = p.stem.replace("-", " ").replace("_", " ").strip().capitalize() or "Field"
    try:
        if p.suffix.lower() == ".json" or text.lstrip().startswith(("{", "[")):
            doc = json.loads(text)
            corners = doc if isinstance(doc, list) else doc.get("boundary")
            if isinstance(doc, dict) and isinstance(doc.get("name"), str):
                name = doc["name"]
            if not isinstance(corners, list):
                raise FieldFileError(f'{p}: expected a "boundary" list of [east, north] corners')
            return Field([(float(c[0]), float(c[1])) for c in corners], name=name)
        lines = [ln.split("#", 1)[0] for ln in text.splitlines()]
        rows = [r for r in csv.reader(ln for ln in lines if ln.strip())]
        header = [c.strip().lower().split("_")[0] for c in rows[0]] if rows else []
        if "east" not in header or "north" not in header:
            raise FieldFileError(
                f"{p}: the CSV header needs east and north columns (metres from the pad)"
            )
        ie, in_ = header.index("east"), header.index("north")
        return Field([(float(r[ie]), float(r[in_])) for r in rows[1:]], name=name)
    except FieldFileError:
        raise
    except (ValueError, IndexError, TypeError, KeyError) as exc:
        raise FieldFileError(f"{p}: {exc}") from exc


# --- The map document the viewer reads -------------------------------------------


def _r(x: float, digits: int = 1) -> float:
    return round(float(x), digits) + 0.0


def dispersion_map(
    d: Dispersion,
    *,
    rocket: str,
    site: dict[str, Any],
    field: Field | None = None,
    generator: str = "apogee",
    replays: dict[int, str] | None = None,
) -> dict[str, Any]:
    """The Monte Carlo run as a JSON-ready document (format ``apogee-dispersion``).

    Holds every run's inputs and results, its thinned flight path (``track``,
    whole metres east, north and up), the nominal flight, the 1/2/3σ
    ellipses, the landing-probability grid, the wind profile and, with a
    ``field``, the boundary and its check. ``replays`` maps run numbers (0 for
    the nominal flight) to the playback file the viewer opens for that run,
    as a path relative to the map file.
    """
    replays = replays or {}

    def track(run: int) -> list[list[int]]:
        return [[round(e), round(n), round(u)] for e, n, u in d.tracks.get(run, ())]

    def extras(run: int) -> dict[str, Any]:
        out: dict[str, Any] = {"track": track(run)}
        if run in replays:
            out["replay"] = replays[run]
        return out

    ok = d.landed
    east, north = d.east[ok], d.north[ok]
    ellipses = sigma_ellipses(east, north)
    grid = landing_grid(east, north)
    keep = grid.p.max() * 1e-3  # leave the empty margins out of the file
    p = np.where(grid.p >= keep, grid.p, 0.0)

    def stats(values: Vector) -> dict[str, float]:
        v = values[np.isfinite(values)]
        q = np.quantile(v, [0.05, 0.5, 0.95])
        return {
            "mean": _r(v.mean()),
            "sd": _r(v.std(ddof=1) if v.size > 1 else 0.0),
            "min": _r(v.min()),
            "p5": _r(q[0]),
            "p50": _r(q[1]),
            "p95": _r(q[2]),
            "max": _r(v.max()),
        }

    drift = np.array([s.apogee_drift for s in d.samples])
    runs = [
        {
            "run": s.run,
            "east": _r(s.east),
            "north": _r(s.north),
            "apogee": _r(s.apogee),
            "apogee_east": _r(s.apogee_east),
            "apogee_north": _r(s.apogee_north),
            "landing_speed": _r(s.landing_speed, 2),
            "flight_time": _r(s.flight_time),
            "wind_speed": _r(s.wind_speed, 2),
            "wind_direction": _r(s.wind_direction),
            "tilt": _r(s.tilt, 2),
            "heading": _r(s.heading),
            "thrust": _r(s.thrust, 4),
            "dry_mass": _r(s.dry_mass, 4),
            "drag": _r(s.drag, 4),
            "parachute_cd": _r(s.parachute_cd, 4),
            **extras(s.run),
        }
        for s in d.samples
        if math.isfinite(s.east) and math.isfinite(s.north)
    ]
    n = d.nominal
    doc: dict[str, Any] = {
        "format": MAP_FORMAT,
        "version": MAP_VERSION,
        "generator": generator,
        "rocket": rocket,
        "site": site,
        "seed": d.seed,
        "scatter": {k: getattr(d.scatter, k) for k in d.scatter.__dataclass_fields__},
        "nominal": {
            "east": _r(n.east),
            "north": _r(n.north),
            "apogee": _r(n.apogee),
            "apogee_east": _r(n.apogee_east),
            "apogee_north": _r(n.apogee_north),
            **extras(0),
        },
        "stats": {
            "apogee": stats(d.apogee),
            "landing_distance": stats(d.landing_distance),
            "apogee_drift": stats(drift),
            "landing_speed": stats(np.array([s.landing_speed for s in d.samples])),
        },
        "ellipses": [
            {
                "sigma": k,
                "probability": _r(e.probability, 4),
                "east": _r(e.east),
                "north": _r(e.north),
                "semi_major": _r(e.semi_major),
                "semi_minor": _r(e.semi_minor),
                "bearing": _r(e.bearing, 2),
                "held": _r(float(np.mean(e.contains(east, north))), 4),
            }
            for k, e in zip((1, 2, 3), ellipses, strict=True)
        ],
        "grid": {
            "east0": _r(grid.east0, 2),
            "north0": _r(grid.north0, 2),
            "cell": grid.cell,
            "rows": grid.shape[0],
            "cols": grid.shape[1],
            "p": [[float(f"{v:.3g}") for v in row] for row in p],
        },
        "runs": runs,
        "not_landed": int((~ok).sum()),
        "field": None,
    }
    if field is not None:
        c = field.check(east, north)
        doc["field"] = {
            "name": field.name,
            "boundary": [[_r(x), _r(y)] for x, y in field.points],
            "area": _r(field.area, 0),
            "inside_fraction": _r(c.inside_fraction, 4),
            "distance_95": _r(c.distance_95),
            "closest": _r(c.closest),
            "fits_3_sigma": c.fits_3_sigma,
            "pad_inside": c.pad_inside,
        }
    return doc


def write_dispersion_map(doc: dict[str, Any], path: str | Path) -> None:
    """Write :func:`dispersion_map`'s document as compact JSON."""
    Path(path).write_text(json.dumps(doc, separators=(",", ":"), allow_nan=False), encoding="utf-8")
