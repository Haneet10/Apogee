r"""Stability through the flight: static margin at every step, not just on the pad.

The margin printed by ``apogee rocket`` is the pad value: Barrowman's centre
of pressure (CP) at low speed against the loaded centre of gravity (CG). In
flight both points move. The CG walks forward as the propellant burns; the CP
moves with Mach number (the fins' lift slope changes through the transonic
region) and moves forward at angle of attack, where the body's cross-flow lift
acts near its planform centroid. :func:`stability_history` evaluates the margin
along a simulated flight with the flight's own Mach number, angle of attack
and burn time::

    >>> from apogee import load_rocket, simulate
    >>> from apogee.cli import example_path
    >>> flight = simulate(load_rocket(example_path("rocket.yaml")), dt=0.02)
    >>> s = stability_history(flight)
    >>> round(s.rail_exit_margin, 2) > 1.5, s.minimum.margin > 1.0
    (True, True)

Margin is ``(x_cp − x_cg) / d`` in calibres (body diameters); positive is
stable. The verdict uses the static margin (CP at zero angle of attack, at the
flight's Mach number and CG), the criterion rocketry rules are written in.
The margin with the flight's own angle of attack is kept alongside: in a
crosswind just off the rail, body lift can pull the CP well forward, and the
verdict adds a note when that drops below one calibre. Rules of thumb used for
the verdict, all advisory:

* below 1.0 calibre the rocket is marginal: gusts and manufacturing errors
  can push it unstable (Barrowman & Barrowman 1966; NAR and Tripoli guidance
  of "one to two calibres");
* above about 3 calibres at rail exit a rocket is overstable and weathercocks
  hard into a crosswind, costing altitude and adding drift upwind.

The window that counts is from rail exit until the airspeed falls back below
``guard_speed`` near apogee (15 m/s by default): on the rail the rocket is
held straight, and near apogee a margin means little because there is no
airflow to act on it.

References: J. Barrowman, "The Practical Calculation of the Aerodynamic
Characteristics of Slender Finned Vehicles", NASA/GSFC thesis 1967; S. Niskanen,
"Development of an Open Source Model Rocket Simulation Software"
(OpenRocket technical documentation), 2009, section 3.2 on CP at angle of attack.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from apogee.aero import Aerodynamics
from apogee.atmosphere import atmosphere
from apogee.flight import Flight

__all__ = [
    "MARGINAL",
    "OVERSTABLE",
    "StabilityHistory",
    "StabilityPoint",
    "stability_history",
]

#: Below this margin [cal] the rocket is called marginal.
MARGINAL = 1.0
#: Above this margin at rail exit [cal] the rocket is called overstable.
OVERSTABLE = 3.0

Vector = NDArray[np.float64]


@dataclass(frozen=True)
class StabilityPoint:
    """The margin at one instant of the flight."""

    t: float
    margin: float
    mach: float
    alpha: float  # degrees


@dataclass(frozen=True)
class StabilityHistory:
    """Margin, CG and CP along a flight (see :func:`stability_history`).

    Arrays share one time base: the flight's steps from ignition to apogee.

    Attributes:
        t: Time after ignition [s].
        mach: Air-relative Mach number.
        alpha: Angle of attack, between the rocket's axis and the airflow [°].
        cg: Centre of gravity aft of the nose tip [m].
        cp: Centre of pressure aft of the nose tip, at this Mach and alpha [m].
        cp_static: Centre of pressure at this Mach and zero angle of attack [m].
        margin: Static margin ``(cp_static − cg) / d`` [calibres], the usual
            stability criterion.
        margin_aoa: ``(cp − cg) / d`` with the flight's angle of attack, which
            body lift pulls forward in a crosswind [calibres].
        q: Dynamic pressure ``½ ρ v²`` from the airspeed [Pa].
        in_window: Steps that count for the verdict (rail exit to guard speed).
        diameter: Reference diameter [m].
        rail_exit_time: When the rocket left the rail [s].
        burnout_time: When the motor burned out [s].
    """

    t: Vector
    mach: Vector
    alpha: Vector
    cg: Vector
    cp: Vector
    cp_static: Vector
    margin: Vector
    margin_aoa: Vector
    q: Vector
    in_window: NDArray[np.bool_]
    diameter: float
    rail_exit_time: float
    burnout_time: float

    def _point(self, i: int, aoa: bool = False) -> StabilityPoint:
        margin = self.margin_aoa[i] if aoa else self.margin[i]
        return StabilityPoint(
            float(self.t[i]), float(margin), float(self.mach[i]), float(self.alpha[i])
        )

    def at(self, t: float) -> StabilityPoint:
        """The sample nearest time ``t``."""
        return self._point(int(np.argmin(np.abs(self.t - t))))

    @property
    def minimum(self) -> StabilityPoint:
        """The lowest margin inside the window that counts."""
        idx = np.flatnonzero(self.in_window)
        if idx.size == 0:
            return self.at(self.rail_exit_time)
        return self._point(int(idx[np.argmin(self.margin[idx])]))

    @property
    def minimum_with_aoa(self) -> StabilityPoint:
        """The lowest margin inside the window once the angle of attack is included."""
        idx = np.flatnonzero(self.in_window)
        if idx.size == 0:
            return self._point(int(np.argmin(np.abs(self.t - self.rail_exit_time))), True)
        return self._point(int(idx[np.argmin(self.margin_aoa[idx])]), True)

    @property
    def maximum(self) -> StabilityPoint:
        """The highest margin inside the window."""
        idx = np.flatnonzero(self.in_window)
        if idx.size == 0:
            return self.at(self.rail_exit_time)
        return self._point(int(idx[np.argmax(self.margin[idx])]))

    @property
    def rail_exit_margin(self) -> float:
        """Margin as the rocket leaves the rail [cal]."""
        return self.at(self.rail_exit_time).margin

    @property
    def burnout_margin(self) -> float:
        """Margin at motor burnout [cal]."""
        return self.at(self.burnout_time).margin

    @property
    def max_q(self) -> tuple[float, float, float]:
        """``(dynamic pressure [Pa], time [s], margin [cal])`` at peak dynamic pressure."""
        i = int(np.argmax(self.q))
        return float(self.q[i]), float(self.t[i]), float(self.margin[i])

    @property
    def cg_travel(self) -> float:
        """How far the CG moves forward from liftoff to burnout [m]."""
        i = int(np.argmin(np.abs(self.t - self.burnout_time)))
        return float(self.cg[0] - self.cg[i])

    def verdict(self) -> tuple[str, list[str]]:
        """A one-word rating and the reasons behind it.

        Returns:
            ``("stable" | "marginal" | "unstable" | "overstable", notes)``.
        """
        low = self.minimum
        notes: list[str] = []
        if low.margin < 0.0:
            word = "unstable"
            notes.append(
                f"the margin goes negative ({low.margin:.2f} cal at {low.t:.1f} s, "
                f"Mach {low.mach:.2f}): the CP is ahead of the CG"
            )
        elif low.margin < MARGINAL:
            word = "marginal"
            notes.append(
                f"the margin drops to {low.margin:.2f} cal at {low.t:.1f} s "
                f"(Mach {low.mach:.2f}); aim for at least {MARGINAL:.0f} cal"
            )
        elif self.rail_exit_margin > OVERSTABLE:
            word = "overstable"
            notes.append(
                f"{self.rail_exit_margin:.1f} cal at rail exit is more than "
                f"{OVERSTABLE:.0f} cal; expect strong weathercocking in wind"
            )
        else:
            word = "stable"
        gust = self.minimum_with_aoa
        if word in ("stable", "overstable") and gust.margin < MARGINAL and gust.alpha >= 3.0:
            notes.append(
                f"in the crosswind off the rail ({gust.alpha:.0f}° angle of attack at "
                f"{gust.t:.1f} s) body lift moves the CP forward to {gust.margin:.2f} cal; "
                "a longer rail or a faster motor shortens that moment"
            )
        return word, notes


def stability_history(flight: Flight, *, guard_speed: float = 15.0) -> StabilityHistory:
    """The static margin at every step from ignition to apogee.

    Args:
        flight: A flight from :func:`apogee.simulate`.
        guard_speed: Airspeed [m/s] below which the margin stops counting near
            apogee (and the angle of attack is reported as zero).
    """
    rocket = flight.rocket
    aero = Aerodynamics(rocket)
    traj = flight.trajectory
    site = flight.site
    end = int(np.searchsorted(flight.t, flight.time_to_apogee, side="right"))
    end = max(end, 2)
    t = flight.t[:end]
    z = traj.altitude[:end]
    wind = np.array([site.wind.velocity(float(h)) for h in z])
    v_air = traj.velocity[:end] - wind
    airspeed = np.linalg.norm(v_air, axis=1)
    atm = atmosphere(np.clip(site.altitude + z, -5000.0, 86000.0))
    mach = airspeed / atm.speed_of_sound
    q = 0.5 * atm.density * airspeed**2
    axis = traj.axis[:end]
    with np.errstate(invalid="ignore", divide="ignore"):
        cos_a = np.einsum("ij,ij->i", axis, v_air) / airspeed
    alpha = np.where(airspeed > guard_speed, np.arccos(np.clip(cos_a, -1.0, 1.0)), 0.0)

    cg = np.array([rocket.mass_properties(float(ti)).cg for ti in t])
    # The CP varies smoothly with Mach; tabulate the static CP and interpolate.
    grid = np.linspace(0.0, max(float(mach.max()), 0.05) * 1.001, 120)
    cp_grid = np.array([aero.center_of_pressure(float(m)) for m in grid])
    cp_static = np.interp(mach, grid, cp_grid)
    cp = np.array(
        [
            aero.center_of_pressure(float(m), float(a)) if a > 1e-4 else float(c0)
            for m, a, c0 in zip(mach, alpha, cp_static, strict=True)
        ]
    )
    d = aero.reference_diameter
    margin = (cp_static - cg) / d
    margin_aoa = (cp - cg) / d

    rail = flight.event("Rail exit")
    rail_t = rail.time if rail else 0.0
    burnout = flight.event("Burnout")
    burn_t = burnout.time if burnout else rocket.burnout_time
    after_rail = t >= rail_t - 1e-9
    slowed = np.flatnonzero(after_rail & (airspeed < guard_speed) & (t > burn_t))
    stop = float(t[slowed[0]]) if slowed.size else math.inf
    in_window = after_rail & (t < stop)

    return StabilityHistory(
        t=np.asarray(t),
        mach=np.asarray(mach),
        alpha=np.degrees(alpha),
        cg=cg,
        cp=cp,
        cp_static=np.asarray(cp_static),
        margin=np.asarray(margin),
        margin_aoa=np.asarray(margin_aoa),
        q=np.asarray(q),
        in_window=in_window,
        diameter=d,
        rail_exit_time=rail_t,
        burnout_time=burn_t,
    )
