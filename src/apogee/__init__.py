"""Apogee: a 6-DOF rocket flight simulator you can read.

The package is built up in layers. Available today:

* :mod:`apogee.atmosphere`: the 1976 US Standard Atmosphere, 0 to 86 km.
* :mod:`apogee.earth`: gravity and geometric/geopotential altitude conversion.
* :mod:`apogee.motor`: RASP ``.eng`` thrust curves, impulse and burning mass.
* :mod:`apogee.components` and :mod:`apogee.rocket`: rocket parts loaded from
  YAML, with mass, centre of gravity and inertia through the burn.
* :mod:`apogee.aero`: Barrowman centre of pressure and stability margin, drag
  build-up against Mach and Reynolds number, and pitch damping.
* :mod:`apogee.environment` and :mod:`apogee.rotation`: launch rail, wind
  profile and quaternion attitude.
* :mod:`apogee.dynamics`: 6-DOF equations of motion and the RK4 integrator.
* :mod:`apogee.flight`: a full flight with events, parachute descent and a
  summary (:func:`simulate`).
* :mod:`apogee.motors` and :mod:`apogee.pick`: the motor catalogue and the
  motor finder that flies every motor that fits.
* :mod:`apogee.stability`: static margin through the whole flight.
* :mod:`apogee.montecarlo`: scattered flights and the landing zone
  (:func:`monte_carlo`).
* :mod:`apogee.landing`: sigma ellipses, the landing-probability grid and
  the recovery-field check behind ``apogee dispersion --map``.
"""

from apogee.aero import Aerodynamics, DragBreakdown
from apogee.atmosphere import AtmosphereState, OutOfAtmosphereError, atmosphere
from apogee.components import MassProperties
from apogee.dynamics import Dynamics, Trajectory, integrate
from apogee.earth import gravity
from apogee.environment import LaunchSite, Wind
from apogee.flight import Event, Flight, FlightError, simulate
from apogee.montecarlo import Dispersion, Scatter, monte_carlo
from apogee.motor import Motor, MotorFileError, load_motor
from apogee.motors import MotorCatalog, MotorNotFoundError
from apogee.pick import pick_motors
from apogee.rocket import Rocket, RocketFileError, load_rocket
from apogee.stability import stability_history

__version__ = "0.6.0"

__all__ = [
    "Aerodynamics",
    "AtmosphereState",
    "Dispersion",
    "DragBreakdown",
    "Dynamics",
    "Event",
    "Flight",
    "FlightError",
    "LaunchSite",
    "MassProperties",
    "Motor",
    "MotorCatalog",
    "MotorFileError",
    "MotorNotFoundError",
    "OutOfAtmosphereError",
    "Rocket",
    "RocketFileError",
    "Scatter",
    "Trajectory",
    "Wind",
    "__version__",
    "atmosphere",
    "gravity",
    "integrate",
    "load_motor",
    "load_rocket",
    "monte_carlo",
    "pick_motors",
    "simulate",
    "stability_history",
]
