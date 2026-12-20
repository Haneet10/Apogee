"""Where the rocket flies from: the launch rail, the site and the wind.

World axes are local east-north-up (ENU) with the origin at the rocket's
centre of gravity as it sits on the rail: ``x`` east, ``y`` north, ``z`` up.
The Earth is flat and does not rotate, which is accurate to well under 0.1 %
for flights of a few kilometres (the Coriolis drift of a 3 km flight is a few
metres).

Quick use::

    >>> from apogee.environment import LaunchSite, Wind
    >>> site = LaunchSite(rail_length=5.2, tilt=5.0, heading=270.0,
    ...                   wind=Wind(speed=6.0, direction=270.0))
    >>> site.rail_direction.round(3) + 0.0             # leaning 5° to the west
    array([-0.087,  0.   ,  0.996])
    >>> site.wind.velocity(10.0).round(2) + 0.0        # a west wind blows east
    array([6., 0., 0.])
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

__all__ = ["LaunchSite", "Wind", "WindProfileError", "load_wind_profile"]

#: One layer of a wind profile: (height above the pad [m], speed [m/s],
#: direction the wind blows from [degrees]).
Layer = tuple[float, float, float]


class WindProfileError(ValueError):
    """A wind profile file that cannot be read, with what to fix."""


def _require_finite(what: str, **values: float) -> None:
    """Reject NaN and infinite inputs, which would otherwise poison the whole flight."""
    for name, value in values.items():
        if not math.isfinite(value):
            raise ValueError(f"{what} {name} must be a finite number, got {value}")


@dataclass(frozen=True)
class Wind:
    """A steady horizontal wind that strengthens with height.

    Speed follows the power law used for the atmospheric boundary layer over
    open ground, ``v(h) = v_ref (h / h_ref)^(1/7)`` (Hellmann exponent 1/7;
    see e.g. J. F. Manwell et al., *Wind Energy Explained*, 2nd ed., §2.3.3).
    Set ``exponent=0`` for the same wind at every height.

    A measured or forecast profile (a balloon sounding, a winds-aloft
    forecast) goes in ``layers`` instead, usually through
    :meth:`from_layers` or :func:`load_wind_profile`. Between layers the
    east and north components are interpolated linearly, so the wind veers
    smoothly rather than swinging through the long way round; above the top
    layer the top wind holds, and below the lowest layer the power law carries
    it down to calm at the ground::

        >>> w = Wind.from_layers([(10, 4, 270), (500, 8, 270), (1500, 12, 300)])
        >>> round(w.speed_at(10), 2), round(w.speed_at(1000), 2), round(w.speed_at(5000), 2)
        (4.0, 9.67, 12.0)

    Attributes:
        speed: Wind speed at the reference height [m/s].
        direction: Where the wind blows *from*, as a compass bearing in
            degrees (0 north, 90 east), the way weather reports give it.
        reference_height: Height above the pad at which ``speed`` was
            measured [m]; 10 m is the meteorological standard.
        exponent: Power-law exponent.
        layers: Optional profile as ``(height, speed, direction)`` rows,
            heights increasing. With layers, ``speed`` and ``direction`` are
            the profile's values at ``reference_height``.
    """

    speed: float = 0.0
    direction: float = 0.0
    reference_height: float = 10.0
    exponent: float = 1.0 / 7.0
    layers: tuple[Layer, ...] = ()
    _h: NDArray[np.float64] = field(init=False, repr=False, compare=False)
    _east: NDArray[np.float64] = field(init=False, repr=False, compare=False)
    _north: NDArray[np.float64] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        _require_finite(
            "wind",
            speed=self.speed,
            direction=self.direction,
            reference_height=self.reference_height,
            exponent=self.exponent,
        )
        if self.speed < 0.0:
            raise ValueError(
                f"wind speed must be zero or positive, got {self.speed}; "
                "use `direction` to say where it comes from"
            )
        if self.reference_height <= 0.0:
            raise ValueError("wind reference height must be positive")
        if self.exponent < 0.0:
            # A negative exponent makes the wind grow without bound towards the pad.
            raise ValueError(f"wind exponent must be zero or positive, got {self.exponent}")
        layers = tuple((float(h), float(v), float(d)) for h, v, d in self.layers)
        object.__setattr__(self, "layers", layers)
        for k, (h, v, d) in enumerate(layers):
            _require_finite(f"wind layer {k + 1}", height=h, speed=v, direction=d)
            if h < 0.0 or v < 0.0:
                raise ValueError(
                    f"wind layer {k + 1}: height and speed must be zero or positive, "
                    f"got {h:g} m and {v:g} m/s"
                )
            if k and h <= layers[k - 1][0]:
                raise ValueError(
                    f"wind layer heights must increase: {h:g} m follows {layers[k - 1][0]:g} m"
                )
        heights = np.array([row[0] for row in layers], dtype=np.float64)
        speeds = np.array([row[1] for row in layers], dtype=np.float64)
        bearings = np.radians(np.array([row[2] for row in layers], dtype=np.float64))
        object.__setattr__(self, "_h", heights)
        object.__setattr__(self, "_east", -speeds * np.sin(bearings))
        object.__setattr__(self, "_north", -speeds * np.cos(bearings))

    @classmethod
    def from_layers(
        cls,
        layers: list[Layer] | tuple[Layer, ...],
        *,
        reference_height: float = 10.0,
        exponent: float = 1.0 / 7.0,
    ) -> Wind:
        """A wind that follows a profile; ``speed``/``direction`` are read off it at 10 m."""
        if not layers:
            raise ValueError("a wind profile needs at least one layer")
        probe = cls(reference_height=reference_height, exponent=exponent, layers=tuple(layers))
        e, n, _ = probe.velocity(reference_height)
        speed = math.hypot(e, n)
        direction = math.degrees(math.atan2(-e, -n)) % 360.0 if speed > 1e-12 else layers[0][2]
        return replace(probe, speed=speed, direction=direction)

    def scaled(self, speed: float, direction: float) -> Wind:
        """The same wind shape with ``speed`` and ``direction`` at the reference height.

        A profile is scaled by ``speed / self.speed`` and turned by
        ``direction - self.direction``, which is how the Monte Carlo study
        scatters a measured profile.
        """
        if not self.layers:
            return replace(self, speed=speed, direction=direction)
        factor = speed / self.speed if self.speed > 0.0 else 1.0
        turn = direction - self.direction
        layers = tuple((h, v * factor, (d + turn) % 360.0) for h, v, d in self.layers)
        return replace(self, speed=speed, direction=direction % 360.0, layers=layers)

    def speed_at(self, height: float) -> float:
        """Wind speed [m/s] at ``height`` metres above the pad."""
        if self.layers:
            e, n, _ = self.velocity(height)
            return math.hypot(e, n)
        if self.exponent == 0.0:
            return self.speed
        if height <= 0.0:
            return 0.0
        return float(self.speed * (height / self.reference_height) ** self.exponent)

    def velocity(self, height: float) -> NDArray[np.float64]:
        """Velocity of the air [m/s] in world axes (east, north, up)."""
        if self.layers:
            h = self._h
            if height < h[0]:
                if height <= 0.0 and self.exponent > 0.0:
                    return np.zeros(3)
                k = 1.0 if self.exponent == 0.0 or h[0] == 0.0 else (height / h[0]) ** self.exponent
                return np.array([self._east[0] * k, self._north[0] * k, 0.0])
            east = float(np.interp(height, h, self._east))
            north = float(np.interp(height, h, self._north))
            return np.array([east, north, 0.0])
        v = self.speed_at(height)
        bearing = math.radians(self.direction)
        # Air moves *towards* the opposite bearing.
        return np.array([-v * math.sin(bearing), -v * math.cos(bearing), 0.0])


_COLUMNS = {
    "height": ("height", "altitude", "h", "z"),
    "speed": ("speed", "wind", "wind_speed", "v"),
    "direction": ("direction", "from", "wind_from", "dir", "bearing"),
}


def _column_key(name: str) -> str | None:
    """Which profile column a header names, ignoring a trailing unit.

    The longest leading run of ``_``-separated words that is a known name
    wins, so ``wind_from_deg`` is a direction and ``wind_speed`` a speed,
    while ``speed_m_s`` and ``speed [m/s]`` still read as a speed.
    """
    words = [w for w in name.replace("[", "_").replace("(", "_").replace(" ", "_").split("_") if w]
    for k in range(len(words), 0, -1):
        candidate = "_".join(words[:k])
        for key, names in _COLUMNS.items():
            if candidate in names:
                return key
    return None


def load_wind_profile(path: str | Path, *, exponent: float = 1.0 / 7.0) -> Wind:
    """Read a layered wind from a CSV file.

    The file has a header naming three columns: height above the pad [m],
    wind speed [m/s] and the direction the wind blows from [degrees]. Units in
    brackets or after an underscore are ignored (``height_m``, ``speed [m/s]``),
    ``#`` starts a comment, and heights in feet can be given as ``height_ft``
    and speeds in knots as ``speed_kt``::

        # winds aloft, Black Rock, 6 Jun
        height_m, speed_m_s, direction_deg
        10, 4, 270
        500, 7, 275
        1500, 11, 290

    Raises:
        WindProfileError: if the file is missing columns or has bad rows.
    """
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise WindProfileError(f"cannot read wind profile {p}: {exc.strerror or exc}") from exc
    lines = [ln.split("#", 1)[0] for ln in text.splitlines()]
    rows = [r for r in csv.reader(ln for ln in lines if ln.strip())]
    if len(rows) < 2:
        raise WindProfileError(
            f"{p}: expected a header (height, speed, direction) and at least one row"
        )
    header = [c.strip().lower() for c in rows[0]]
    where: dict[str, int] = {}
    scale = {"height": 1.0, "speed": 1.0}
    for i, name in enumerate(header):
        key = _column_key(name)
        if key is not None and key not in where:
            where[key] = i
            if key == "height" and ("ft" in name or "feet" in name):
                scale["height"] = 0.3048
            if key == "speed" and ("kt" in name or "knot" in name):
                scale["speed"] = 1852.0 / 3600.0
    missing = [k for k in _COLUMNS if k not in where]
    if missing:
        raise WindProfileError(
            f"{p}: the header needs height, speed and direction columns; "
            f"could not find {', '.join(missing)} in {', '.join(header)}"
        )
    layers: list[Layer] = []
    for n, row in enumerate(rows[1:], start=2):
        try:
            layers.append(
                (
                    float(row[where["height"]]) * scale["height"],
                    float(row[where["speed"]]) * scale["speed"],
                    float(row[where["direction"]]),
                )
            )
        except (ValueError, IndexError) as exc:
            raise WindProfileError(f"{p}, row {n}: expected three numbers, got {row}") from exc
    layers.sort(key=lambda r: r[0])
    try:
        return Wind.from_layers(layers, exponent=exponent)
    except ValueError as exc:
        raise WindProfileError(f"{p}: {exc}") from exc


@dataclass(frozen=True)
class LaunchSite:
    """The launch rail and the ground around it.

    Attributes:
        rail_length: Distance the rocket is guided before it flies free [m]
            (rail length minus the gap between the aft rail button and the
            rail's lower end).
        tilt: Rail angle from vertical [degrees]. Ranges allow up to about 20°.
        heading: Compass bearing the rail leans towards [degrees]; matters only
            when ``tilt`` is not zero. Leaning slightly *into* the wind keeps
            the rocket closer to the pad.
        altitude: Height of the pad above sea level [m].
        wind: The wind.
    """

    rail_length: float = 5.0
    tilt: float = 0.0
    heading: float = 0.0
    altitude: float = 0.0
    wind: Wind = field(default_factory=Wind)

    def __post_init__(self) -> None:
        _require_finite(
            "launch site",
            rail_length=self.rail_length,
            tilt=self.tilt,
            heading=self.heading,
            altitude=self.altitude,
        )
        if self.rail_length < 0.0:
            raise ValueError(f"rail length must be zero or positive, got {self.rail_length}")
        if not 0.0 <= self.tilt < 90.0:
            raise ValueError(f"rail tilt must be between 0° and 90° from vertical, got {self.tilt}")

    @property
    def rail_direction(self) -> NDArray[np.float64]:
        """Unit vector along the rail, pointing up it (world axes)."""
        tilt = math.radians(self.tilt)
        bearing = math.radians(self.heading)
        return np.array(
            [
                math.sin(tilt) * math.sin(bearing),
                math.sin(tilt) * math.cos(bearing),
                math.cos(tilt),
            ]
        )
