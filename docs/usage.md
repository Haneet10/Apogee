# Usage guide: from a design to launch day

This guide walks one rocket through the whole job, in the order you would do it for a real launch: describe the rocket, check it, pick a motor, check it stays stable, fly it, plan the recovery field, and (if it carries airbrakes) fly it to an exact height. Every step is one command; each section links to the page with the method and the validation behind it.

Install once:

```bash
pip install git+https://github.com/Haneet10/Apogee
apogee --help
```

Every command works with no file at all: it uses the built-in example, **Kestrel**, a 4-inch fiberglass rocket on a 75 mm Cesaroni M1670. Swap in your own file whenever you are ready. Lengths, masses and altitudes take units (`300mm`, `12in`, `450g`, `10000ft`); results are always SI with the units in the column headings.

## 1. Describe the rocket

Write a YAML file nose to tail ([every setting](rocket.md)), or bring an OpenRocket design:

```bash
apogee import my_design.ork          # writes my_design.yaml, lists anything approximated
```

Every command also reads `.ork` files directly, so you can keep designing in OpenRocket and fly the file as it is. The mapping and its limits are in [`openrocket.md`](openrocket.md).

## 2. Check the build

```bash
apogee rocket my_rocket.yaml         # every part, then mass, CG and inertia dry, at liftoff and at burnout
apogee aero my_rocket.yaml           # centre of pressure, margin, and drag from Mach 0.1 to 2
```

Look at two numbers before anything else. The **liftoff mass** should match your scale once the rocket is built: if it does not, give the heavy parts their weighed `mass:` and the CG follows. The **static margin** should be between about 1 and 3 calibres; under 1 the command tells you what to change (more fin area or nose weight).

If you have measured drag (wind tunnel, CFD or a previous flight's data), add a `drag_curve:` CSV and every later step uses it instead of the drag build-up ([`aerodynamics.md`](aerodynamics.md)).

## 3. Pick a motor

```bash
apogee motors --fits my_rocket.yaml               # what goes in the mount
apogee pick my_rocket.yaml                         # fly every one that fits, highest first
apogee pick my_rocket.yaml --target 3000           # closest to 3,000 m first
apogee pick my_rocket.yaml --ceiling 18000ft --adapters --csv picks.csv
```

`apogee pick` flies each motor through the full simulation and grades it against the NAR thrust-to-weight rule, a 15.8 m/s rail exit and the stability margin through the flight. A `!` marks a warning, an arrow the best motor that passes everything. Put the one you choose in the rocket file with `motor: {name: Cesaroni M1670}`. Details: [`motors.md`](motors.md). The finder's apogees and ranking are checked against OpenRocket on twelve motors in [`validation.md`](validation.md#motor-finder-against-openrocket).

## 4. Make sure it stays stable

```bash
apogee stability my_rocket.yaml --wind 8           # the margin from liftoff to apogee in a stiff wind
apogee stability my_rocket.yaml --csv margin.csv   # every step, for your own plots
```

The margin grows as the motor burns (the CG moves forward) and changes with Mach number. The verdict counts from rail exit; in a crosswind the report also calls out the moment just off the rail, when the rocket is slow and the wind's angle is largest. If that note appears, a longer rail or a faster-starting motor helps. Method: [`stability.md`](stability.md).

## 5. Fly it and watch it

```bash
apogee simulate my_rocket.yaml --wind 4 --json flight.json
```

You get the event table (rail exit, burnout, apogee, deployments, landing) and the summary, with plain warnings for a slow rail exit, a hard landing or a missing parachute. Every step goes to a CSV. Open [the viewer](https://haneet10.github.io/Apogee/), choose **Open flight** and drop `flight.json` on it to watch the flight in 3D with its plots, telemetry and stability strip. Keys: `Space` play and pause, `←` `→` step, `,` `.` slower and faster, `C` cycle the camera. Launch settings: `--rail`, `--tilt`, `--heading`, `--into-wind`, `--wind`, `--wind-from`, `--wind-profile`, `--elevation`. Guide: [`flight.md`](flight.md), [`viewer.md`](viewer.md).

## 6. Plan the recovery field

```bash
apogee dispersion my_rocket.yaml --wind 4 --budget
apogee dispersion my_rocket.yaml --wind-profile winds.csv --field field.csv --runs 500 --map landing.json --replays landing/
```

The first line flies 100 scattered flights (wind, rail, mass, impulse, drag and parachutes each a little off) and reports the spread of apogees, the 95 % landing ellipse and the radius that holds 95 % of landings. `--budget` adds which input drives that spread, so you know what is worth measuring: for Kestrel the apogee uncertainty is half drag, half motor, and the landing point is all wind.

The second line is the launch-day version: the forecast winds aloft, your field's boundary (corners in metres east and north of the pad), enough runs for a reliable ellipse shape, and a map file for the viewer's **Landing** view, where every landing is a dot you can replay in 3D. Details: [`dispersion.md`](dispersion.md).

## 7. Fly to an exact apogee (airbrakes)

```bash
apogee simulate examples/kestrel-airbrakes.yaml --wind 4 --target 4400
apogee airbrakes examples/kestrel-airbrakes.yaml --runs 100
```

A rocket with an `airbrakes` part and a `flight_computer` section flies its own simulated avionics: noisy sensors, a Kalman filter, drag learned in flight and a controller that sets the panels to stop on the target. `apogee airbrakes` flies the same scattered flights with and without them and reports how much they tighten the apogee. Model and limits: [`airbrakes.md`](airbrakes.md).

## 8. Share the design space

```bash
apogee explore examples/kestrel-airbrakes.yaml --winds 0 4 8 --targets 3000 4000 --out viewer/flights/designs
```

`apogee explore` flies every motor that fits in every wind and at every airbrake target, in parallel, and writes the grid the viewer's design strip plays: pick a motor, wind and target on the page and the flight changes without any code running in the browser. Links keep the choice (`?motor=L2200G&wind=8&target=4000`). Details: [`viewer.md`](viewer.md#the-design-panel).

## From Python

Everything above is a function:

```python
from apogee import LaunchSite, Wind, load_rocket, simulate
from apogee.budget import error_budget
from apogee.montecarlo import monte_carlo
from apogee.motors import MotorCatalog
from apogee.pick import pick_motors
from apogee.stability import stability_history

rocket = load_rocket("my_rocket.yaml")
site = LaunchSite(rail_length=5.2, wind=Wind(speed=4.0, direction=270))

flight = simulate(rocket, site)                              # one flight
margin = stability_history(flight).minimum.margin            # lowest margin in flight [cal]
picks = pick_motors(rocket, MotorCatalog.load(), site, target=3000)
spread = monte_carlo(rocket, site, runs=200).ellipse(0.95)   # landing zone
budget = error_budget(rocket, site)                          # what drives it
budget.ranked("apogee")[0].label                             # 'Drag'
```

## Command reference

| Command | What it answers |
|---|---|
| `apogee rocket` | What does it weigh, where is the CG, what are the inertias? |
| `apogee aero` | Where is the CP, what is the margin, what is the drag across the Mach range? |
| `apogee motor NAME` | What does this motor deliver (impulse, class, curve)? |
| `apogee motors` | Which motors exist, and which fit my mount? |
| `apogee pick` | Which motor should I fly? |
| `apogee stability` | Is it stable through the whole flight, in this wind? |
| `apogee simulate` | How high, how fast, where does it land? |
| `apogee dispersion` | How big a field do I need, and which uncertainty drives it? |
| `apogee airbrakes` | How close do the airbrakes get to the target over many flights? |
| `apogee explore` | What does every motor, wind and target do, for the viewer? |
| `apogee import` | Turn an OpenRocket design into a rocket file. |
| `apogee atmosphere` | Standard-atmosphere properties at any altitude. |

Every command has `--help` with its options and an example.
