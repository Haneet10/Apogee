r"""Drag coefficient from a table: wind-tunnel, CFD, flight-test or another program's.

Apogee normally builds the zero-lift drag coefficient up from the geometry (see
:mod:`apogee.aero`). When you have better numbers, give them as a table of Cd
against Mach number and every flight uses them instead:

.. code-block:: yaml

    drag_curve: kestrel-cd.csv          # mach, cd  [, cd_thrusting]

or inline::

    drag_curve:
      mach: [0.1, 0.5, 0.9, 1.2, 2.0]
      cd:   [0.48, 0.50, 0.60, 0.57, 0.42]

The CSV needs a header row naming a Mach column (``mach``, ``M``) and a Cd
column (``cd``, ``cd_power_off``, ``coast``); an optional third column
(``cd_thrusting``, ``cd_power_on``, ``burn``) gives the motor-on values, which
are usually lower because the exhaust fills part of the base. Without it the
same Cd is used throughout. Values are interpolated linearly in Mach and held
flat outside the table. Lines starting with ``#`` are comments.

    >>> curve = DragCurve.from_rows([(0.1, 0.5), (1.0, 0.7)], source="test")
    >>> curve.cd(0.55), curve.cd(3.0)
    (0.6, 0.7)

The coefficient is on the rocket's reference area (the largest body
cross-section), as OpenRocket and RASAero report it. Airbrake drag is added on
top, and the drag multiplier of a Monte Carlo run still scales it.
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

__all__ = ["DragCurve", "DragCurveError", "load_drag_curve"]

_MACH = ("mach", "m", "mach_number")
_COAST = ("cd", "cd_power_off", "cd_off", "coast", "cd_coast", "power_off")
_BURN = ("cd_thrusting", "cd_power_on", "cd_on", "burn", "cd_burn", "power_on", "thrusting")


class DragCurveError(ValueError):
    """A drag table that cannot be used; the message says what to fix."""


@dataclass(frozen=True)
class DragCurve:
    """Zero-lift drag coefficient against Mach number.

    Attributes:
        mach: Mach numbers, strictly increasing.
        coast: Cd with the motor off at each Mach number.
        thrusting: Cd with the motor burning, or ``None`` to use ``coast``.
        source: Where the numbers came from, for reports.
    """

    mach: NDArray[np.float64]
    coast: NDArray[np.float64]
    thrusting: NDArray[np.float64] | None = None
    source: str = "table"

    def __post_init__(self) -> None:
        mach = np.asarray(self.mach, dtype=np.float64)
        coast = np.asarray(self.coast, dtype=np.float64)
        burn = None if self.thrusting is None else np.asarray(self.thrusting, dtype=np.float64)
        if mach.ndim != 1 or len(mach) < 2:
            raise DragCurveError("a drag curve needs at least two Mach numbers")
        for label, arr in (("cd", coast), ("cd_thrusting", burn)):
            if arr is not None and arr.shape != mach.shape:
                raise DragCurveError(
                    f"{label} has {len(arr)} values for {len(mach)} Mach numbers; "
                    "give one per Mach number"
                )
        if not np.all(np.isfinite(mach)) or np.any(mach < 0.0):
            raise DragCurveError("Mach numbers must be finite and zero or more")
        if np.any(np.diff(mach) <= 0.0):
            k = int(np.argmax(np.diff(mach) <= 0.0)) + 1
            raise DragCurveError(f"Mach numbers must increase: {mach[k]:g} follows {mach[k - 1]:g}")
        for label, arr in (("cd", coast), ("cd_thrusting", burn)):
            if arr is None:
                continue
            if not np.all(np.isfinite(arr)) or np.any(arr <= 0.0):
                bad = arr[~(np.isfinite(arr) & (arr > 0.0))][0]
                raise DragCurveError(f"{label} values must be positive numbers, got {bad:g}")
            if np.any(arr > 5.0):
                raise DragCurveError(
                    f"{label} {arr.max():g} is implausibly high for a rocket's Cd; "
                    "check the column and that it is on the body's frontal area"
                )
        object.__setattr__(self, "mach", mach)
        object.__setattr__(self, "coast", coast)
        object.__setattr__(self, "thrusting", burn)

    @classmethod
    def from_rows(cls, rows: Iterable[Sequence[float]], *, source: str = "table") -> DragCurve:
        """Build from ``(mach, cd)`` or ``(mach, cd, cd_thrusting)`` rows."""
        data = [tuple(float(v) for v in r) for r in rows]
        if not data:
            raise DragCurveError("the drag curve is empty")
        widths = {len(r) for r in data}
        if widths not in ({2}, {3}):
            raise DragCurveError(
                "give every row as (mach, cd) or every row as (mach, cd, cd_thrusting)"
            )
        cols = list(zip(*data, strict=True))
        burn = np.array(cols[2]) if len(cols) == 3 else None
        return cls(np.array(cols[0]), np.array(cols[1]), burn, source)

    def cd(self, mach: float, *, thrusting: bool = False) -> float:
        """Cd at ``mach``, interpolated linearly and held flat past either end."""
        table = self.thrusting if thrusting and self.thrusting is not None else self.coast
        return float(np.interp(mach, self.mach, table))

    @property
    def mach_range(self) -> tuple[float, float]:
        """Lowest and highest Mach number in the table."""
        return float(self.mach[0]), float(self.mach[-1])


def _pick(header: list[str], names: tuple[str, ...]) -> int | None:
    keys = [h.strip().lower().replace(" ", "_").replace("-", "_") for h in header]
    for name in names:
        if name in keys:
            return keys.index(name)
    return None


def parse_drag_csv(text: str, source: str = "drag curve") -> DragCurve:
    """Read a drag table from CSV text (see the module docstring for columns)."""
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        raise DragCurveError(f"{source}: no data; expected a header row and Mach, Cd rows")
    rows = list(csv.reader(io.StringIO("\n".join(lines))))
    header = rows[0]
    i_mach, i_cd = _pick(header, _MACH), _pick(header, _COAST)
    if i_mach is None or i_cd is None:
        raise DragCurveError(
            f"{source}: the header {', '.join(h.strip() for h in header)!r} needs a Mach "
            "column (mach) and a Cd column (cd); add cd_thrusting for motor-on values"
        )
    i_burn = _pick(header, _BURN)
    data: list[tuple[float, ...]] = []
    for n, row in enumerate(rows[1:], start=2):
        cells = [c.strip() for c in row]
        try:
            values = [float(cells[i_mach]), float(cells[i_cd])]
            if i_burn is not None:
                values.append(float(cells[i_burn]))
        except (ValueError, IndexError):
            raise DragCurveError(
                f"{source}: data row {n - 1} ({', '.join(cells)}) needs numbers in every column"
            ) from None
        if not all(math.isfinite(v) for v in values):
            raise DragCurveError(f"{source}: data row {n - 1} has a value that is not finite")
        data.append(tuple(values))
    try:
        return DragCurve.from_rows(data, source=source)
    except DragCurveError as exc:
        raise DragCurveError(f"{source}: {exc}") from None


def load_drag_curve(path: str | Path) -> DragCurve:
    """Read a drag table from a CSV file.

    Raises:
        FileNotFoundError: If the file does not exist.
        DragCurveError: If its columns or values cannot be used.
    """
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise FileNotFoundError(f"drag curve file not found: {p}") from None
    return parse_drag_csv(text, p.name)
