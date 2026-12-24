# Apogee

**A rocket flight simulator you can read.** Give it a rocket (nose cone, body tube, fins, motor) and it predicts the whole flight: how high it goes, how fast, how stable it is, and where it lands. Results are checked against analytic solutions and against RocketPy, an independent peer-reviewed simulator: the two agree on apogee to 0.03 %.

Give the rocket **airbrakes** and Apogee flies a simulated flight computer too: noisy barometer and IMU, a Kalman filter, in-flight drag learning and a predictive controller that opens the panels just enough to stop on a target apogee. Over 100 scattered flights it cuts the apogee spread from ±217 m flown passively to ±5.8 m, with 98 flights within 15 m of the target.

**[Watch Kestrel fly itself to 4,400 m in 3D, then re-fly it on another motor, wind or target →](https://haneet10.github.io/Apogee/)**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/viewer-dark.png">
  <img alt="The Apogee flight viewer three seconds into Kestrel AB's flight: the design strip with five motors, wind and airbrake target above the summary, an intro card over the 3D chase view of the rocket under thrust, and live telemetry" src="docs/img/viewer-light.png">
</picture>

## Quick start

```bash
pip install git+https://github.com/Haneet10/Apogee
apogee simulate --wind 4
```

New here? The [usage guide](docs/usage.md) walks one rocket from a design to launch day, one command per step. With no file every command flies the built-in example, Kestrel: a 4-inch fiberglass rocket on a 75 mm M motor, launched into a 4 m/s west wind.

```
Event                     Time  Altitude  Speed
                           [s]       [m]  [m/s]
──────────────────────  ──────  ────────  ─────
Rail exit                 0.32       5.0   40.5
Burnout                   3.90     1,204  489.8
Apogee                   27.70     4,921    3.4
Drogue parachute opens   27.70     4,921    3.4
Main parachute opens    265.32       300   18.7
Landing                 321.20       0.0    6.1

Apogee            4,921 m above the pad, 27.7 s after ignition
Max speed         516 m/s (Mach 1.53) at 3.3 s
Max acceleration  19.6 g at 0.15 s
Off the rail      40.5 m/s
Stability         2.38 cal off the rail, at least 2.38 cal in flight (stable; details: apogee stability)
Descent           17.5 m/s under the drogue parachute, then 5.3 m/s under the main parachute
Landing           2,074 m E of the pad (bearing 90°) at 5.3 m/s
Flight time       321.2 s

Wrote 8,642 time steps to kestrel-flight.csv
```

Every time step goes to the CSV for plotting. Add `--json flight.json` and open the file in the [flight viewer](https://haneet10.github.io/Apogee/) to watch it play back. Set the launch with `--rail`, `--tilt`, `--heading`, `--wind`, `--wind-from` and `--elevation`; plain-language warnings flag a slow rail exit, a hard landing or a missing parachute. Full guide: [`docs/flight.md`](docs/flight.md).

### Watch it fly

```bash
apogee simulate my_rocket.yaml --json flight.json
```

Open [haneet10.github.io/Apogee](https://haneet10.github.io/Apogee/), choose **Open flight** (or drop the file on the page) and the flight plays back in 3D: the rocket modelled from its own design file (nose profile, body sections, fins, airbrake panels), its exhaust plume and smoke trail drifting in the wind, the drogue and main canopies opening, all over terrain under a day or dusk sky. A directed camera cuts from a ground tracking camera at liftoff to a chase camera for the coast; **Chase**, **Ground** and **Orbit** pin one. Altitude, speed, acceleration and airbrake extension plot against time, with live telemetry, the flight computer's predicted apogee, the rocket's outline tilting with its attitude (CG and CP marked), and every event one click away. Play at 1× to 64×, scrub the timeline or the plots, and use the keyboard (`Space`, `←` `→`, `,` `.`, `C`). The file is read in your browser and never uploaded. The page opens on Kestrel AB, flown by the current code on every push, with a **design strip** that re-flies it on any of five motors, three winds and five airbrake settings (75 flights computed ahead of time by `apogee explore`) and a chart of every motor's apogee and airbrake reach in the chosen wind. Details and the file formats: [`docs/viewer.md`](docs/viewer.md).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/viewer-design-dark.png">
  <img alt="The viewer's design chart: five motors on a kilometre axis in an 8 m/s wind, each with its passive apogee, the height its airbrakes can take away hatched, a dashed 4,000 m target line and where each motor tops out" src="docs/img/viewer-design-light.png">
</picture>

![Landing points of 300 simulated Kestrel flights scattered around a 95 % landing ellipse, 2 km east of the pad](docs/img/dispersion.png)

### Fly to an exact apogee

```bash
apogee simulate examples/kestrel-airbrakes.yaml --wind 4
```

Kestrel AB is Kestrel with a four-panel airbrake bay and a 4,400 m target. After the usual event table it reports how the flight computer did:

```
Target apogee      4,400 m
Reached            4,402.7 m (+2.7 m, +0.06 %)
Without airbrakes  4,778 m (+378 m)
Airbrakes          opened at 8.3 s, Mach 0.80; 19 % open on average, 22 % at most
Drag learned       0.918 × the pre-flight drag model
```

The flight computer never sees the true state. It reads a 1.5 m barometer and a 0.3 m/s² accelerometer at 50 Hz, fuses them in a Kalman filter, learns the rocket's real drag from its deceleration, predicts its own apogee ten times a second and sets the panels (rate-limited, only below Mach 0.8) so the prediction lands on the target. `apogee airbrakes` flies the same scattered flights with and without it:

```

                      Mean apogee  Mean miss  1σ miss  Worst miss  Within ±15 m
                              [m]        [m]      [m]         [m]
────────────────────  ───────────  ─────────  ───────  ──────────  ────────────
Passive                     4,841     +440.7    216.6       964.6           0 %
Airbrakes                   4,401       +0.6      5.8        47.0          98 %
Airbrakes, reachable        4,401       +1.0      4.7        47.0          99 %

The airbrakes cut the 1σ apogee scatter from 217 m to 5.8 m.
1 of 100 flights could not reach the target even with the airbrakes stowed (they only add drag); the last row leaves them out.
```

![Left: the predicted apogee converging on the 4,400 m target as the airbrakes open. Right: apogee miss of 100 scattered flights, passive against airbrakes](docs/img/airbrakes.png)

Method, the full model and what it leaves out: [`docs/airbrakes.md`](docs/airbrakes.md).

### The rocket

```bash
apogee rocket
```

`apogee rocket` lists every part of Kestrel, then the numbers that matter for flight:

```
                Mass       CG  Ixx roll  Iyy pitch
                [kg]     [mm]   [kg·m²]    [kg·m²]
─────────────  ─────  ───────  ────────  ─────────
Dry, no motor  5.731  1,392.0   0.01348      3.154
Liftoff        10.96  1,756.8   0.01865      5.004
Burnout        7.861  1,599.2   0.01647      4.164

Motor   CTI M1670-BS  ·  class M  ·  6,026 N·s  ·  3.90 s burn
Thrust-to-weight at liftoff 14.4 average, 20.5 peak
The CG moves 158 mm forward as the propellant burns.
```

### Where will it land?

```bash
apogee dispersion --wind 4
```

`apogee dispersion` flies the rocket 100 times with the wind, rail angle, airframe mass, motor impulse, drag and parachutes each scattered by a realistic amount, then sizes the recovery area:

```
                         Nominal   Mean   1σ    5 %   95 %
────────────────  ─────  ───────  ─────  ───  ─────  ─────
Apogee            [m]      4,921  4,988  226  4,659  5,363
Landing distance  [m]      2,073  2,032  500  1,197  2,757

Landing zone  95 % ellipse centred 1,946 m E of the pad
              3,003 m long (axis bearing 161°) by 2,275 m wide; it holds 94 % of these flights
Recovery      95 % of flights land within 2,757 m of the pad
```

Every flight goes to a CSV. Each uncertainty has its own flag (`--wind-scatter 2`, `--impulse-scatter 5`, ...). Feed it the winds aloft and your recovery field to see the 1σ, 2σ and 3σ ellipses and whether they fit:

```bash
apogee dispersion --wind-profile examples/winds-aloft.csv --field examples/sod-farm.csv --map landing.json
```

```
Sod farm  1,859.0 ha, 7 corners
  Inside       93.0 % of landings
  Margin       more than 5 % land outside; the 95th percentile is 80 m beyond the boundary
  3σ ellipse   crosses the boundary
```

Add `--replays landing/` and open the map in the [viewer](https://haneet10.github.io/Apogee/#landing): every landing is a dot on a range map of the field, with the ellipses over the landing-probability field and a wind rose; point at one to see its path over the ground and the walk from the pad, and replay that exact flight in 3D.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/viewer-landing-dark.png">
  <img alt="The viewer's landing-zone map: 100 Kestrel landings over a hatched sod farm, the 1, 2 and 3 sigma ellipses over a shaded probability field, one run's path drawn from the pad to its landing 4.4 km east-south-east, a wind rose, and the recovery summary: 93 % of landings in the field" src="docs/img/viewer-landing-light.png">
</picture>

Which uncertainty is worth pinning down? `--budget` moves each input by its 1σ on its own (17 more flights) and splits the spread between them:

```
Input           ±1σ     Apogee  Share  Landing  Share
                           [m]    [%]      [m]    [%]
──────────────  ──────  ──────  ─────  ───────  ─────
Drag            ±5 %      -157     52       55      1
Motor impulse   ±3 %      +150     47       63      1
Airframe mass   ±2 %       -17      1       29      0
Wind speed      ±1 m/s      -8      0      529     48
Wind direction  ±15°        +0      0      537     49
```

Half the apogee uncertainty is drag, so one test flight to measure the drag coefficient is worth more than anything else; the landing point is all wind, direction as much as speed. The defaults, the layered wind, the probability grid, the budget and the map file are in [`docs/dispersion.md`](docs/dispersion.md).

### Which motor?

```bash
apogee motors --fits examples/rocket.yaml   # the catalogue, filtered to what fits
apogee pick --target 3000                   # fly every motor that fits, closest first
```

Apogee carries sixteen certified K to M motors (and reads your own `.eng` and `.rse` folders). `apogee pick` swaps each one that fits into the rocket, flies the full 6-DOF simulation and grades it against the NAR safety code's thrust-to-weight rule, a 52 ft/s rail-exit speed and the stability margin through the flight:

```
   Motor               Ø  Impulse  Apogee  Mach   Max  Off rail   T/W  Margin  Drift
                    [mm]    [N·s]     [m]         [g]     [m/s]         [cal]    [m]
─  ───────────────  ────  ───────  ──────  ────  ────  ────────  ────  ──────  ─────
!  AeroTech M650W     75    6,006   5,570  1.17  11.5      32.5   4.9    2.51      0
→  Cesaroni M1670     75    6,026   4,938  1.53  19.2      40.5  14.4    2.38      0
   AeroTech L2200G    75    5,104   4,168  1.41  31.8      48.6  20.7    2.39      0
   Cesaroni L851      75    3,679   3,268  1.02  10.1      28.4   9.1    2.45      0
```

Same impulse, 600 m apart: the slow-burning M650W loses far less to drag, but it only just clears the thrust-to-weight advice. `apogee explore --winds 0 4 8 --targets 3000 4000` flies every motor in every wind and at every airbrake target in one go (in parallel) and writes the grid the viewer's design strip plays. Details: [`docs/motors.md`](docs/motors.md), [`docs/viewer.md`](docs/viewer.md#the-design-panel).

### Your own rocket

Describe it in a YAML file, nose to tail. Lengths and masses take units (`mm`, `in`, `g`, `oz`...), and any part you have weighed can carry its real `mass`:

```yaml
name: My first rocket
motor:
  file: Estes_C6.eng            # any RASP .eng file, or `name: Cesaroni M1670` from `apogee motors`
components:
  - nose_cone: {shape: ogive, length: 100mm, diameter: 24.8mm, thickness: 1.5mm, material: polystyrene}
  - body_tube:
      length: 300mm
      thickness: 0.5mm
      material: cardboard
      contents:
        - inner_tube: {length: 70mm, diameter: 19mm, thickness: 0.5mm, material: cardboard}
        - fins: {count: 3, root_chord: 60mm, tip_chord: 30mm, span: 45mm, sweep: 30mm, thickness: 2.4mm, material: balsa}
        - parachute: {diameter: 300mm, mass: 10g, position: 40mm}
```

```bash
apogee simulate my_rocket.yaml   # the whole flight
apogee rocket my_rocket.yaml     # parts, mass, CG and inertia
apogee motor Estes_C6.eng        # impulse, class check, thrust curve
apogee stability my_rocket.yaml  # static margin through the whole flight
```

Every setting is listed in [`docs/rocket.md`](docs/rocket.md). Typos get a pointed answer: `unknown setting 'lenght'; did you mean 'length'?`

Already drew it in OpenRocket? Fly the `.ork` file as it is, or turn it into a YAML file to keep editing:

```bash
apogee simulate my_design.ork
apogee import my_design.ork      # writes my_design.yaml and lists anything it approximated
```

Nose cones, tubes, rings, fins, parachutes, mass components, mass overrides and the motor all carry over; `examples/kestrel.ork` imports to exactly the same rocket as `examples/rocket.yaml` (mass, CG and CP to 10⁻⁹). Mapping and limits: [`docs/openrocket.md`](docs/openrocket.md).

### Will it fly straight?

```bash
apogee aero my_rocket.yaml
```

`apogee aero` finds the centre of pressure, the static margin off the rail and at burnout, and the drag coefficient from Mach 0.1 to 2, split by source. For Kestrel:

```
            CG     CP  Margin
          [mm]   [mm]   [cal]
───────  ─────  ─────  ──────
Liftoff  1,757  1,990    2.28
Burnout  1,599  1,990    3.83
Off the rail: stable. The margin grows as the CG moves forward through the burn.
At 5° angle of attack the body's own lift moves the CP to 1,865 mm (liftoff margin 1.06 cal).

Mach         Re  Friction   Fins   Base   Nose  Cd coast  Cd burn     CP
      [million]                                                     [mm]
────  ─────────  ────────  ─────  ─────  ─────  ────────  ───────  ─────
0.10        5.9     0.354  0.009  0.121  0.000     0.484    0.418  1,990
0.20       11.7     0.341  0.010  0.125  0.000     0.475    0.408  1,991
0.30       17.6     0.339  0.011  0.132  0.000     0.482    0.410  1,992
0.40       23.5     0.336  0.013  0.141  0.000     0.490    0.414  1,994
0.50       29.4     0.333  0.016  0.152  0.000     0.502    0.420  1,997
0.60       35.2     0.330  0.021  0.167  0.000     0.517    0.427  2,000
0.70       41.1     0.325  0.027  0.184  0.000     0.536    0.437  2,004
0.80       47.0     0.320  0.037  0.203  0.000     0.561    0.451  2,009
0.90       52.8     0.314  0.059  0.225  0.006     0.605    0.483  2,015
1.00       58.7     0.290  0.053  0.250  0.020     0.613    0.478  2,025
1.20       70.4     0.272  0.055  0.208  0.040     0.574    0.462  2,043
1.50       88.1     0.243  0.056  0.167  0.040     0.506    0.416  2,067
2.00      117.4     0.199  0.056  0.125  0.040     0.420    0.353  2,001
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/viewer-stability-dark.png">
  <img alt="The viewer's stability panel: Kestrel drawn on its side with the CG and CP markers 3.04 calibres apart one second after liftoff, and the static margin plotted from ignition to apogee with the crosswind dip off the rail" src="docs/img/viewer-stability-light.png">
</picture>

A margin under 1 calibre gets a plain warning and a fix (more fin area or nose weight). `apogee stability` follows the margin through the whole flight, with the CG moving as the motor burns and the CP moving with Mach number and angle of attack; method in [`docs/stability.md`](docs/stability.md). The [viewer](https://haneet10.github.io/Apogee/) plays it back alongside the flight, as above. Add `finish: smooth_paint` (or `polished`, `unfinished`, ...) to the rocket file to see what a better finish is worth. Method and validation: [`docs/aerodynamics.md`](docs/aerodynamics.md).

### From Python

```python
from apogee import LaunchSite, Wind, load_rocket, simulate

flight = simulate(load_rocket("examples/rocket.yaml"),
                  LaunchSite(rail_length=5.2, wind=Wind(speed=4.0, direction=270)))

flight.apogee                              # 4,921 m above the pad
flight.event("Main parachute opens").time  # 265.3 s
flight.landing_distance                    # 2,075 m downwind
flight.trajectory.position                 # every step, east-north-up [m]

from apogee.playback import write_playback
write_playback(flight, "flight.json")      # for the browser viewer
```

Thrust, gravity, drag, the air's sideways push at the centre of pressure, aerodynamic and jet damping, the launch rail and a wind that strengthens with height all act on the rocket at every step. The lower-level 6-DOF solver (`Dynamics`, `integrate`) is documented in [`docs/dynamics.md`](docs/dynamics.md).

### The atmosphere

```bash
apogee atmosphere 0 1.5km 10000ft
```

```
Altitude    Temp    Temp  Pressure   Density  Sound speed  Viscosity
     [m]     [K]    [°C]      [Pa]   [kg/m³]        [m/s]    [µPa·s]
────────  ──────  ──────  ────────  ────────  ───────────  ─────────
       0  288.15   15.00   101,325    1.2250       340.29    17.8938
   1,500  278.40    5.25    84,560    1.0581       334.49    17.4196
   3,048  268.35   -4.80    69,695   0.90477       328.39    16.9221
```

Altitudes take `m` (the default), `km` or `ft`. Leave them out for a table from sea level to 20 km, or add `--csv` to pipe the numbers into a spreadsheet. From Python:

```python
from apogee import atmosphere

air = atmosphere(1500.0)   # metres above sea level; NumPy arrays work too
air.density                # 1.0581 kg/m³
```

## What it does

- Load a rocket from a readable YAML file and a motor from any standard `.eng` thrust curve
- Work out mass, centre of gravity and moments of inertia, and how they change as the motor burns
- Pick a motor: search a catalogue of certified thrust curves (plus your own), then fly every one that fits and rank them with safety checks
- Find the centre of pressure and stability margin, and the drag coefficient across the speed range, and follow the margin through the whole flight
- Fly the rocket in six degrees of freedom (position *and* orientation) off a tilted rail, with wind and weathercocking
- Open drogue and main parachutes at apogee or a set altitude, drift with the wind and land
- Report apogee, max speed and acceleration, rail-exit speed, descent rates and the landing point, and write every step to CSV
- Scatter the wind, rail, build and motor over hundreds of flights and map the 95 % landing zone; explore the map and replay any landing in the browser
- Split the scatter into an error budget: which input (drag, impulse, wind...) drives the apogee and the landing point
- Read OpenRocket designs (`.ork`) directly, or translate them into rocket files
- Agree with an independent simulator (RocketPy) to 0.1 % on the ascent, with the remaining differences explained
- Fly active airbrakes to a target apogee with a simulated flight computer (noisy sensors, Kalman filter, drag learning, predictive control), and measure how well it does over hundreds of scattered flights
- Play any flight back in the browser in cinematic 3D: the rocket built from its design, plume, smoke, canopies, terrain, directed cameras, plots and events on one clock

## For engineers

- Full flight: events (rail exit, burnout, apogee, deployment, landing) located by bisection on the cubic Hermite interpolant between RK4 steps, then a 3-DOF point-mass descent under the open canopies with a step limited by the drag relaxation rate. Event positions exact to 10⁻⁶ m, apogee converged to 0.2 mm, sink rates within 0.08 % of terminal velocity. Method and validation: [`docs/flight.md`](docs/flight.md)
- Rigid-body 6-DOF equations with quaternion attitude, variable mass, aerodynamic and jet damping, launch-rail constraint and power-law wind, integrated with fixed-step RK4. Checked against vacuum ballistics (10⁻⁹ m), the rocket equation through Kestrel's real burn (5 × 10⁻⁸), torque-free precession with momentum and energy conservation, and the linear pitch-oscillation frequency (0.01 %). Method and validation: [`docs/dynamics.md`](docs/dynamics.md)
- 1976 US Standard Atmosphere, -5 to 86 km, matching every published table value tested to within 0.007 % (the table's own rounding) and checked for hydrostatic balance. Method and validation: [`docs/atmosphere.md`](docs/atmosphere.md)
- Mass model: closed-form hollow cylinders, nose cones integrated as shells of revolution (six profiles, Crowell 1996), trapezoidal fin sets integrated strip by strip, combined with the parallel-axis theorem. Motor propellant burns in proportion to delivered impulse. Every part is checked against a closed-form result, and the example motor's curve integrates to its published 6,026 N·s within 0.006 %. Method and validation: [`docs/rocket.md`](docs/rocket.md)
- Aerodynamics: Barrowman normal-force slopes and CP (nose CP from volume, fins with body interference and Diederich compressibility, Bonney/Ackeret above Mach 1.5), Galejs body lift at angle of attack, Niskanen/Hoerner drag build-up (roughness-limited skin friction, fin edges, base drag reduced by the motor plume) against Mach and Reynolds number, supersonic slender-body wave drag for smooth noses, and pitch damping. Fin and whole-rocket CP match Barrowman's equations worked by hand to 10⁻⁶ nose CPs match six closed forms, and nose wave drag matches von Kármán's `(d/L)²` to 10⁻⁴. Method and validation: [`docs/aerodynamics.md`](docs/aerodynamics.md)
- Validation against RocketPy 1.13 (independent 6-DOF code, LSODA integrator) on the same inputs: apogee, time to apogee, max speed, burnout altitude and deployment time within 0.1 %, static margin identical to three decimals, in calm air and in a crosswind. Re-checked on every commit. Details: [`docs/validation.md`](docs/validation.md)
- Validation against OpenRocket 23.09, run headless on the same `.ork` designs (Kestrel and two of OpenRocket's own examples): mass and CG to a few grams and a millimetre, subsonic CP and CNα to 0.01 %, power-off Cd within 1.5 % from Mach 0.1 to 2.5, and on the same drag the flights within 0.15 % on the way up. It settles the crosswind gap with RocketPy (Apogee and OpenRocket weathercock alike) and explains the one systematic difference: Apogee removes the nozzle area from the base drag while the motor burns, OpenRocket does not, worth 3.6 % of Kestrel's apogee. Details: [`docs/validation.md`](docs/validation.md#validation-against-openrocket)
- Your own drag numbers: a `drag_curve` CSV (Mach, Cd, optional motor-on Cd) from a wind tunnel, CFD or flight data replaces the drag build-up for every flight. Fin edges `rounded`, `square` or `airfoil` set their pressure drag as in OpenRocket.
- Active airbrakes: a flight computer closed around the 6-DOF solver. Gaussian barometer and accelerometer noise, a three-state Kalman filter (white-jerk model, Joseph-form update), burnout detected from the estimate, in-flight drag-ratio learning, a point-mass RK4 apogee predictor checked against the 6-DOF coast to 0.5 %, and a regula falsi solve for the panel setting with a deadband and a low-speed hold. Panel drag `½ρV²·cd·A·δ` with a slew-rate-limited servo, Mach lockout and burnout lockout, all verified by tests. Method and limitations: [`docs/airbrakes.md`](docs/airbrakes.md)
- Flight viewer: ES modules with three.js (vendored, no build step) for the 3D view and 2D canvases for the plots, falling back to a hand-written orthographic line drawing where WebGL is missing, fed by a versioned JSON playback format. Samples are thinned by phase (0.02 s under thrust, 0.1 s coasting, 0.5 s under canopy) with the event steps always kept, so 8,500 RK4 steps become about 1,000 and linear playback stays within 0.5 m of the solution on the way up (tested). Respects `prefers-reduced-motion` and the system colour scheme. Details: [`docs/viewer.md`](docs/viewer.md)
- Motor finder: catalogue of certified RASP curves (bundled, `APOGEE_MOTOR_PATH`, `--motor-dir`) with name normalisation and fuzzy suggestions; mount fit by diameter, length and overhang with standard-size adapters; each candidate flown through the full 6-DOF solver in parallel and graded against the NAR HPR Safety Code thrust-to-weight rule, NASA Student Launch's 52 ft/s rail exit and in-flight stability. Curves integrate to their certified impulse within 1 %. Details: [`docs/motors.md`](docs/motors.md)
- Stability through the flight: static margin from the Mach-dependent Barrowman CP against the burning CG at every step, plus the margin with the flight's own angle of attack (Galejs body lift), max dynamic pressure and a verdict over the rail-exit-to-apogee window. Checked against the aerodynamic model at fixed instants (0.005 cal) and the crosswind velocity triangle at rail exit (0.6°). Details: [`docs/stability.md`](docs/stability.md)
- Design tools checked against independent results: OpenRocket 23.09 flew Kestrel on all twelve motors the finder flies, and on the same thrust curve and drag every apogee agrees within 0.3 % and the ranking matches; the stability margin agrees with OpenRocket's within 0.22 calibres through every ascent; the linear error budget matches a 1,000-flight Monte Carlo run within its sampling error, input by input. Details: [`docs/validation.md`](docs/validation.md#the-design-tools)
- Error budget: first-order uncertainty propagation (GUM, JCGM 100:2008 §5.1) with central-difference sensitivities, landing covariance `Σ cᵢcᵢᵀ` and its ellipse, shares of variance per input; the one second-order effect it misses (a turned wind shortening the drift by cos θ, 65 m on Kestrel) is shown and tested. Method: [`docs/dispersion.md`](docs/dispersion.md#which-uncertainty-matters-the-error-budget)
- Monte Carlo dispersion: seeded, parallel, reproducible for any worker count; landing ellipse from the covariance's eigenvectors and the χ² quantile, tested on known rotated Gaussians (axes within 1 %, coverage within 0.6 %). Landing-zone map: layered winds aloft (component interpolation, scaled and turned per draw), 1/2/3σ ellipses at their two-dimensional probabilities, a kernel-density landing-probability grid (Scott bandwidth), and a field-boundary check by signed distance. Method: [`docs/dispersion.md`](docs/dispersion.md)
- OpenRocket import: the `.ork` XML (zipped, gzipped or plain) translated part by part into Apogee's rocket description, positions resolved from OpenRocket's axial-offset methods, `auto` radii from the parts around them, parachute and shock-cord masses computed as OpenRocket does, motors not in the catalogue read from an `.eng` or RockSim `.rse` file saved beside the design, and anything Apogee cannot represent exactly kept as mass at its centre of gravity or reported. Mapping and validation: [`docs/openrocket.md`](docs/openrocket.md)

## Development

```bash
git clone https://github.com/Haneet10/Apogee && cd Apogee
pip install -e ".[dev]"
pytest            # unit tests and doctests
ruff check . && mypy
```

Changes by version: [`CHANGELOG.md`](CHANGELOG.md).

Python 3.11+, NumPy and PyYAML for the solver, pytest for tests, plain HTML/JS (plus a vendored three.js) for the viewer.
