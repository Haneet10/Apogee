# Validation against RocketPy and OpenRocket

**Apogee and two independent simulators fly the same rocket and agree within a tenth of a percent on the way up.** RocketPy checks the flight mechanics on the same inputs; OpenRocket, run on the same `.ork` design, checks the mass, centre of pressure and drag models as well. This page shows both comparisons, what they do and do not prove, and where the programs differ. The [design tools](#the-design-tools) (motor finder, stability through the flight, error budget) are checked at the end.

![Apogee and RocketPy altitude traces overlaid in calm air, and the ground track of a flight in a 4 m/s west wind](img/validation-rocketpy.png)

## The reference

[RocketPy](https://github.com/RocketPy-Team/RocketPy) 1.13.0 is an open-source 6-DOF simulator for high-power rockets, published in the *Journal of Spacecraft and Rockets* (Ceotto et al., 58(4), 2021) and checked by its authors against real flights. It shares no code with Apogee: it has its own equations of motion, an adaptive LSODA integrator (Apogee uses fixed-step RK4), its own Barrowman lift and centre of pressure, its own motor mass model, launch rail and parachute descent.

RocketPy is given Apogee's own drag curve, so this part tests the flight mechanics. The [OpenRocket comparison](#validation-against-openrocket) below tests the models that produce those inputs.

### Same inputs, independent flight mechanics

Both simulators are given:

| Input | Source |
|---|---|
| Geometry: nose, body, fins, motor position | `examples/rocket.yaml` |
| Dry mass, CG, moments of inertia | Apogee's mass model ([rocket.md](rocket.md)) |
| Zero-lift drag coefficient against Mach, motor on and off | Apogee's drag build-up ([aerodynamics.md](aerodynamics.md)); RocketPy has no drag model of its own and always takes a Cd curve |
| Thrust curve and propellant mass | `examples/motors/Cesaroni_M1670.eng` |
| Atmosphere, gravity | 1976 US Standard Atmosphere, gravity falling with height |
| Launch rail, wind profile, parachutes | the same numbers in both |

Everything downstream is computed separately: thrust and burning mass over time, normal force and centre of pressure, rail exit, weathercocking, the trajectory, event timing and descent. So the comparison tests Apogee's flight mechanics. It does not test the drag or mass models, which are checked against closed-form and published results on their own pages.

The script that produced the reference is [`validation/rocketpy_reference.py`](../validation/rocketpy_reference.py); its output is committed in [`validation/rocketpy/`](../validation/rocketpy/), and [`tests/test_validation.py`](../tests/test_validation.py) re-flies both cases on every commit and fails if Apogee drifts from these numbers.

## Results

### Calm air, vertical 5 m rail

| Quantity | Apogee | RocketPy | Difference |
|---|--:|--:|--:|
| Apogee | 4,938.1 m | 4,939.6 m | -0.03 % |
| Time to apogee | 27.69 s | 27.70 s | -0.03 % |
| Max speed | 515.8 m/s | 515.9 m/s | -0.01 % |
| Max Mach | 1.531 | 1.533 | -0.08 % |
| Max acceleration | 19.61 g | 19.54 g | +0.33 % |
| Rail exit speed | 40.48 m/s | 40.48 m/s | +0.01 % |
| Altitude at burnout | 1,206.3 m | 1,206.4 m | -0.01 % |
| Main parachute opens | 265.9 s | 266.0 s | -0.02 % |
| Landing | 321.8 s | 319.1 s | +0.86 % |
| Landing distance | 0 m | 10 m | -10 m |
| Static margin, liftoff | 2.285 cal | 2.285 cal | +0.00 % |
| Static margin, burnout | 3.830 cal | 3.830 cal | +0.00 % |

### 4 m/s west wind, rail tilted 5° east

| Quantity | Apogee | RocketPy | Difference |
|---|--:|--:|--:|
| Apogee | 4,931.3 m | 4,936.6 m | -0.11 % |
| Time to apogee | 27.68 s | 27.69 s | -0.04 % |
| Max speed | 515.8 m/s | 515.8 m/s | +0.00 % |
| Max Mach | 1.531 | 1.532 | -0.09 % |
| Max acceleration | 19.61 g | 19.55 g | +0.32 % |
| Rail exit speed | 40.49 m/s | 40.48 m/s | +0.02 % |
| Altitude at burnout | 1,204.7 m | 1,205.4 m | -0.06 % |
| Main parachute opens | 265.6 s | 265.9 s | -0.08 % |
| Landing | 321.5 s | 319.0 s | +0.80 % |
| Landing distance | 2,829 m | 2,680 m | +149 m |
| Static margin, liftoff | 2.285 cal | 2.285 cal | +0.00 % |
| Static margin, burnout | 3.830 cal | 3.830 cal | +0.00 % |

## Reading the differences

**The ascent agrees to 0.1 %.** Apogee, time to apogee, peak speed and burnout altitude all match to within 0.1 % in both cases, through a supersonic burn and a 24-second coast, with different integrators. The static margins match to three decimals: RocketPy's Barrowman centre of pressure and Apogee's are the same 1,990 mm. The 0.3 % in peak acceleration is the sampling of a sharp thrust spike in the first 0.15 s.

**Descent takes 0.9 % longer in Apogee because it keeps the drogue.** Under the drogue the two descend at the same speed (17.5 m/s). When the main opens, RocketPy replaces the drogue with it, while Apogee, like OpenRocket, keeps both canopies open, as they are on a real dual-deploy rocket where the drogue stays tied to the airframe. The extra drag area (Cd·A 4.50 m² against 4.07 m²) gives 5.29 m/s against 5.57 m/s under the main, the ratio √(4.50/4.07) = 1.05 expected for terminal velocity.

**The calm landing point differs by 10 m because RocketPy includes the Earth's rotation.** Its Coriolis term pushes a rising rocket west; Apogee assumes a flat, non-rotating Earth, a negligible effect at hobby scale.

**Wind drift on the way up is where they differ: Apogee drifts 149 m further downwind.** From apogee to the ground the two drift 2,356 m and 2,334 m, within 1 %. The gap opens in the first second after the rail, while the rocket turns into the relative wind:

| Diagnostic, 4 m/s wind, vertical rail | Apogee | RocketPy |
|---|--:|--:|
| Restoring moment just off the rail | 1.32 N·m | 3.25 N·m |
| Same, without body lift | 2.19 N·m | 3.25 N·m |
| Linear Barrowman by hand, `q A CNα (x_cp − x_cg) sin α` | 2.07 N·m | |
| Body axis from vertical at 2 s | 3.6° | 4.6° |
| Drift at apogee | 254 m W | 386 m W |

(The diagnostics in this table were measured before fins gained edge shapes; that drag change moves them by a few metres, not the conclusion.) Most of the gap is a modelling choice. Leaving the rail at 40 m/s into a 3.6 m/s crosswind, Kestrel meets the air at 5° angle of attack, where Apogee adds the body's cross-flow lift (Galejs), as OpenRocket does. That lift acts ahead of the CG and cuts the restoring moment by 40 %, so Apogee's rocket turns into the wind more slowly. With body lift switched off, Apogee's drift at apogee grows from 254 m to 298 m. The rest comes from RocketPy's restoring moment itself, which is about 1.5 times the linear Barrowman value worked by hand from the same CNα and centre of pressure, even though both codes report identical CNα (11.67 per radian at Mach 0.1) and CP. Apogee's moment matches the hand calculation, and its pitch dynamics match the linear oscillation frequency to 0.01 % ([dynamics.md](dynamics.md)).

What it means in practice: for Kestrel in a 4 m/s wind the two simulators' landing points are 149 m apart after a 2.8 km drift, well inside the landing zone that the Monte Carlo scatter of wind and build tolerances predicts ([dispersion.md](dispersion.md)). OpenRocket settles which side of the gap is right: flown on the same drag in the same crosswind, Apogee and OpenRocket turn into the wind alike (2.70° and 2.78° off vertical at 2 s, 229 m and 250 m upwind at apogee; [below](#weathercocking-settled)). RocketPy's stronger restoring moment is the outlier.

## Validation against OpenRocket

[OpenRocket](https://openrocket.info) 23.09 is the design tool most hobby and student rockets are drawn in. Its aerodynamics follow S. Niskanen's thesis (*Development of an Open Source Model Rocket Simulation Software*, Helsinki University of Technology, 2009): Barrowman normal force and centre of pressure with body lift, a component drag build-up, and its own 6-DOF flight. It shares no code with Apogee. Unlike the RocketPy comparison, nothing is handed across: each program reads the same `.ork` design and works out mass, CG, CP, drag and the flight itself.

![Left: Kestrel's zero-lift drag coefficient against Mach number from OpenRocket and from Apogee, coasting and with the motor burning. Right: the calm ascent from OpenRocket, from Apogee on OpenRocket's drag, and from Apogee on its own drag](img/validation-openrocket.png)

`validation/openrocket_reference.py` downloads the OpenRocket 23.09 release (checked against its SHA-256), compiles [`OpenRocketReference.java`](../validation/OpenRocketReference.java) against it and runs OpenRocket headless on `examples/kestrel.ork` and on two of the example designs that ship inside OpenRocket. Its output is committed in [`validation/openrocket/`](../validation/openrocket/); [`tests/test_openrocket_validation.py`](../tests/test_openrocket_validation.py) re-flies Kestrel on every commit. OpenRocket 23.09 has one wind speed for the whole flight, so these cases use a uniform 4 m/s wind rather than Apogee's usual 1/7 power law.

### Kestrel: mass, centre of pressure and drag

| Quantity | OpenRocket | Apogee | Difference |
|---|--:|--:|--:|
| Dry mass | 5.7267 kg | 5.7310 kg | +0.07 % |
| Dry CG | 1,391.2 mm | 1,392.0 mm | +0.8 mm |
| Liftoff mass | 10.9577 kg | 10.9620 kg | +0.04 % |
| Liftoff CG | 1,756.6 mm | 1,756.8 mm | +0.3 mm |
| CP, Mach 0.3 | 1,992.0 mm | 1,992.4 mm | +0.4 mm |
| CNα, Mach 0.3 | 11.74 /rad | 11.74 /rad | +0.00 % |
| CP, Mach 0.9 | 2,026.1 mm | 2,014.8 mm | -11.3 mm |
| CNα, Mach 0.9 | 12.53 /rad | 12.53 /rad | -0.00 % |
| CP, Mach 1.5 | 2,036.6 mm | 2,066.9 mm | +30.3 mm |
| CNα, Mach 1.5 | 12.23 /rad | 14.84 /rad | +21.30 % |

| Mach | OpenRocket | Apogee | Apogee, motor burning | Difference (off) |
|--:|--:|--:|--:|--:|
| 0.1 | 0.483 | 0.484 | 0.418 | +0.2 % |
| 0.3 | 0.479 | 0.482 | 0.410 | +0.6 % |
| 0.6 | 0.514 | 0.517 | 0.427 | +0.5 % |
| 0.9 | 0.596 | 0.605 | 0.483 | +1.5 % |
| 1.0 | 0.607 | 0.613 | 0.478 | +0.9 % |
| 1.2 | 0.569 | 0.574 | 0.462 | +0.9 % |
| 1.5 | 0.508 | 0.506 | 0.416 | -0.5 % |
| 2.0 | 0.419 | 0.420 | 0.353 | +0.2 % |

Mass and CG agree to a few grams and a millimetre. CP and normal-force slope agree to 0.4 mm and 0.01 % below Mach 0.8, where both use Barrowman's method. Above Mach 1.3 the fin lift differs: Apogee uses linear supersonic thin-wing theory with a tip correction, OpenRocket Barrowman's third-order (Busemann) method, which gives 20 % less fin lift at Mach 1.5 and moves its CP 30 mm forward. Neither is clearly better there without wind-tunnel data; Apogee's margin above Mach 1.3 is the less conservative of the two, and `apogee aero` already warns that its supersonic numbers are less certain.

The power-off drag agrees within 1.5 % from Mach 0.1 to 2.5. Getting there took one fix this comparison found: Apogee used to give every fin a square trailing edge (full base drag) behind a rounded leading edge. Fins now carry OpenRocket's three edge shapes, `rounded` (the default, half the base drag behind), `square` and `airfoil` ([aerodynamics.md](aerodynamics.md#drag)).

### Kestrel: the flight

Each flight twice: Apogee on its own drag, and Apogee on OpenRocket's drag table (through a [`drag_curve`](aerodynamics.md#your-own-drag-numbers)), which leaves the flight mechanics as the only difference.

**Calm air, vertical 5 m rail**

| Quantity | OpenRocket | Apogee, own drag | Apogee, OpenRocket's drag |
|---|--:|--:|--:|
| Apogee | 4,764.5 m | 4,938.1 m (+3.64 %) | 4,759.1 m (-0.11 %) |
| Time to apogee | 27.37 s | 27.69 s (+1.18 %) | 27.33 s (-0.13 %) |
| Max speed | 500.3 m/s | 515.8 m/s (+3.11 %) | 500.1 m/s (-0.03 %) |
| Max Mach | 1.485 | 1.531 (+3.15 %) | 1.484 (-0.03 %) |
| Rail exit speed | 40.59 m/s | 40.48 m/s (-0.26 %) | 40.48 m/s (-0.27 %) |
| Landing | 312.3 s | 321.8 s (+3.05 %) | 313.3 s (+0.33 %) |
| Landing distance | 0 m | 0 m (-0 m) | 0 m (-0 m) |

**4 m/s uniform west wind, rail tilted 5° east**

| Quantity | OpenRocket | Apogee, own drag | Apogee, OpenRocket's drag |
|---|--:|--:|--:|
| Apogee | 4,753.5 m | 4,926.2 m (+3.63 %) | 4,747.6 m (-0.12 %) |
| Time to apogee | 27.37 s | 27.69 s (+1.19 %) | 27.34 s (-0.11 %) |
| Max speed | 500.3 m/s | 515.9 m/s (+3.11 %) | 500.2 m/s (-0.03 %) |
| Max Mach | 1.484 | 1.531 (+3.15 %) | 1.484 (-0.02 %) |
| Rail exit speed | 40.60 m/s | 40.49 m/s (-0.26 %) | 40.48 m/s (-0.27 %) |
| Landing | 311.4 s | 321.4 s (+3.19 %) | 312.9 s (+0.47 %) |
| Landing distance | 1,595 m | 1,663 m (+68 m) | 1,618 m (+22 m) |

**4 m/s uniform west wind, vertical rail**

| Quantity | OpenRocket | Apogee, own drag | Apogee, OpenRocket's drag |
|---|--:|--:|--:|
| Apogee | 4,754.3 m | 4,929.2 m (+3.68 %) | 4,750.4 m (-0.08 %) |
| Time to apogee | 27.37 s | 27.70 s (+1.20 %) | 27.34 s (-0.10 %) |
| Max speed | 500.1 m/s | 515.7 m/s (+3.12 %) | 500.0 m/s (-0.03 %) |
| Max Mach | 1.485 | 1.532 (+3.15 %) | 1.484 (-0.02 %) |
| Rail exit speed | 40.58 m/s | 40.48 m/s (-0.25 %) | 40.48 m/s (-0.26 %) |
| Landing | 311.5 s | 321.5 s (+3.21 %) | 313.0 s (+0.49 %) |
| Landing distance | 859 m | 910 m (+50 m) | 887 m (+28 m) |

**On the same drag the two agree to 0.15 % on the way up**, in all three cases: apogee, time to apogee, peak speed and Mach. Rail exit speed is 0.3 % lower in Apogee, most likely from how the two start the rocket moving on the rail (OpenRocket holds it until thrust exceeds weight, at 0.088 s).

**On their own drag models Apogee flies 3.6 % higher, and the whole difference is the base drag while the motor burns.** Apogee takes the nozzle's area out of the base drag during the burn, since the exhaust fills it; OpenRocket 23.09 keeps the full base drag. For Kestrel's 75 mm motor in a 102 mm tail that is a 14 % lower Cd during the burn (the dashed line in the figure). With the motor-on reduction switched off, Apogee's apogee comes within 1 % of OpenRocket's (checked in the tests). Apogee's treatment is the usual one in rocketry drag tools that separate power-on and power-off drag (RASAero, for one).

### Weathercocking settled

The RocketPy comparison above left a gap: off the rail in a crosswind, Apogee turned into the wind more slowly than RocketPy. OpenRocket models body lift at angle of attack as Apogee does, and on the same drag the two weathercock alike:

| 4 m/s crosswind, vertical rail | OpenRocket | Apogee, same drag |
|---|--:|--:|
| Body axis from vertical at 2 s | 2.78° | 2.70° |
| Drift at apogee | 250 m W | 229 m W |
| Landing distance | 859 m | 887 m |

So the gap with RocketPy comes from RocketPy's restoring moment (about 1.5 times the linear Barrowman value), not from Apogee.

### OpenRocket's example designs

Two of the designs that ship with OpenRocket import into Apogee, each with a motor that is not in Apogee's catalogue. The reference script saves the thrust curve OpenRocket used beside each design as a RockSim `.rse` file, exactly as a user would save one from thrustcurve.org, and the importer picks it up. These are compared on each program's own models.

*A simple model rocket* (Estes C6, 25 mm body, launch lug):

| Quantity | OpenRocket | Apogee | Difference |
|---|--:|--:|--:|
| Dry mass | 0.0482 kg | 0.0476 kg | -1.09 % |
| Dry CG | 205.5 mm | 205.1 mm | -0.4 mm |
| Liftoff mass | 0.0713 kg | 0.0707 kg | -0.74 % |
| Liftoff CG | 259.8 mm | 259.9 mm | +0.1 mm |
| CP, Mach 0.3 | 319.8 mm | 319.8 mm | -0.0 mm |
| CNα, Mach 0.3 | 11.97 /rad | 11.97 /rad | -0.00 % |
| CP, Mach 0.9 | 326.3 mm | 323.6 mm | -2.7 mm |
| CNα, Mach 0.9 | 12.88 /rad | 12.88 /rad | +0.00 % |
| CP, Mach 1.5 | 330.3 mm | 332.0 mm | +1.7 mm |
| CNα, Mach 1.5 | 12.78 /rad | 15.40 /rad | +20.47 % |

| Quantity | OpenRocket | Apogee, own drag | Apogee, OpenRocket's drag |
|---|--:|--:|--:|
| Apogee | 319.6 m | 336.9 m (+5.40 %) | 323.8 m (+1.29 %) |
| Time to apogee | 7.35 s | 8.00 s (+8.82 %) | 7.84 s (+6.72 %) |
| Max speed | 95.5 m/s | 98.6 m/s (+3.30 %) | 96.1 m/s (+0.59 %) |
| Max Mach | 0.281 | 0.290 (+3.33 %) | 0.283 (+0.62 %) |
| Rail exit speed | 17.65 m/s | 17.44 m/s (-1.18 %) | 17.44 m/s (-1.20 %) |
| Landing | 84.4 s | 89.4 s (+5.92 %) | 86.1 s (+2.01 %) |
| Landing distance | 0 m | 0 m (-0 m) | 0 m (-0 m) |

*Dual parachute deployment* (AeroTech H999N, 57 mm, square-edged fins, drogue and main):

| Quantity | OpenRocket | Apogee | Difference |
|---|--:|--:|--:|
| Dry mass | 1.3608 kg | 1.3608 kg | -0.00 % |
| Dry CG | 879.1 mm | 871.7 mm | -7.4 mm |
| Liftoff mass | 1.6918 kg | 1.6918 kg | -0.00 % |
| Liftoff CG | 979.7 mm | 972.7 mm | -7.0 mm |
| CP, Mach 0.3 | 1,204.7 mm | 1,204.7 mm | +0.0 mm |
| CNα, Mach 0.3 | 14.71 /rad | 14.71 /rad | +0.01 % |
| CP, Mach 0.9 | 1,220.8 mm | 1,213.7 mm | -7.1 mm |
| CNα, Mach 0.9 | 15.54 /rad | 15.54 /rad | +0.01 % |
| CP, Mach 1.5 | 1,219.8 mm | 1,236.1 mm | +16.4 mm |
| CNα, Mach 1.5 | 14.44 /rad | 18.08 /rad | +25.16 % |

| Quantity | OpenRocket | Apogee, own drag | Apogee, OpenRocket's drag |
|---|--:|--:|--:|
| Apogee | 898.3 m | 897.1 m (-0.13 %) | 894.5 m (-0.42 %) |
| Time to apogee | 12.22 s | 12.20 s (-0.14 %) | 12.18 s (-0.27 %) |
| Max speed | 190.8 m/s | 190.6 m/s (-0.13 %) | 190.3 m/s (-0.28 %) |
| Max Mach | 0.561 | 0.560 (-0.10 %) | 0.559 (-0.26 %) |
| Rail exit speed | 35.97 m/s | 35.47 m/s (-1.38 %) | 35.47 m/s (-1.38 %) |
| Landing | 76.8 s | 80.1 s (+4.18 %) | 79.9 s (+4.02 %) |
| Landing distance | 1 m | 0 m (-1 m) | 0 m (-1 m) |

Running these found two importer bugs, both fixed: a body tube with an automatic radius took the number OpenRocket stored after `auto` (which can be stale: 50 mm instead of 25 mm for the model rocket, doubling its reference area), and a stage mass override was silently dropped when the motor came from a file beside the design. With them fixed, the dual-deploy rocket's mass matches to the gram and its apogee to 0.13 %.

What is left, and why:

- **The model rocket flies 5 % higher in Apogee.** Its launch lug is left out of Apogee's model (OpenRocket gives it 0.039 of the rocket's Cd of 0.63 at Mach 0.3), Apogee's motor-on base drag is lower, and in OpenRocket the C6's 5 s delay fires the ejection charge 0.5 s before apogee, which caps its apogee and starts the descent early. Apogee opens the parachute at apogee (the importer notes this).
- **The dual-deploy rocket lands 3 to 4 s later in Apogee.** Both descend at 4.24 m/s under the main, but OpenRocket's event detection under the drogue runs in coarse steps and opens the main about 15 m below its 152 m setting; Apogee opens it at 152 m.
- **The dual-deploy rocket's CG is 7 mm further forward in Apogee.** The total matches only because the stage mass override adds the missing 461 g as ballast at the parts' CG; where OpenRocket places that mass is not traced yet, so this offset is an open item rather than an explained one.

## The design tools

Week 2 added tools that pick a motor, follow the stability margin through the flight and size the landing zone. Each is checked here against an independent result: OpenRocket for the first two, and a large Monte Carlo run for the error budget. Everything below is regenerated by [`validation/design_report.py`](../validation/design_report.py) from the committed OpenRocket reference, and [`tests/test_openrocket_validation.py`](../tests/test_openrocket_validation.py) and [`tests/test_budget.py`](../tests/test_budget.py) hold Apogee to it on every commit.

![Left: Kestrel's apogee on twelve motors in OpenRocket and Apogee. Middle and right: each uncertain input's 1σ effect on apogee and on the landing point, from the error budget and fitted to 1,000 Monte Carlo flights](img/validation-design.png)

### Motor finder against OpenRocket

OpenRocket 23.09 flew Kestrel (from `examples/kestrel.ork`, calm air, 5 m rail) on each of the twelve catalogue motors that `apogee pick --adapters` flies, swapping its own thrust curve into the same mount with the same 15 mm overhang ([`validation/openrocket_reference.py`](../validation/openrocket_reference.py)). Apogee flew each motor three ways:

* **Same curve and drag**: OpenRocket's thrust curve and its power-off drag table. Only the flight mechanics differ.
* **`apogee pick`**: Apogee's catalogue curve and its own drag build-up, exactly what the motor finder reports.
* **Base drag kept**: Apogee's own drag build-up, but with the full base drag kept while the motor burns, as OpenRocket does.

| Motor | Impulse [N·s] Apogee / OR | Burn [s] | OpenRocket [m] | Same curve and drag | `apogee pick` | Base drag kept | Rank OR / pick |
|---|--:|--:|--:|--:|--:|--:|:-:|
| AeroTech M650W | 6,006 / 6,006 | 9.4 | 5,068 | 5,062 m (-0.12 %) | 5,570 m (+9.9 %) | 5,032 m (-0.7 %) | 1 / 1 |
| Cesaroni M1670 | 6,026 / 6,026 | 3.7 | 4,765 | 4,759 m (-0.11 %) | 4,938 m (+3.6 %) | 4,741 m (-0.5 %) | 2 / 2 |
| AeroTech L2200G | 5,104 / 5,104 | 2.3 | 4,081 | 4,076 m (-0.12 %) | 4,168 m (+2.1 %) | 4,056 m (-0.6 %) | 3 / 3 |
| Cesaroni L851 | 3,679 / 3,679 | 4.3 | 3,198 | 3,193 m (-0.14 %) | 3,268 m (+2.2 %) | 3,176 m (-0.7 %) | 4 / 4 |
| AeroTech K1000T | 2,497 / 2,497 | 2.5 | 2,297 | 2,294 m (-0.16 %) | 2,327 m (+1.3 %) | 2,288 m (-0.4 %) | 5 / 5 |
| Cesaroni K260 | 2,282 / 2,282 | 8.5 | 2,209 | 2,205 m (-0.19 %) | 2,252 m (+1.9 %) | 2,200 m (-0.4 %) | 6 / 6 |
| AeroTech K828FJ | 2,072 / 2,160 | 2.5 | 2,027 | 2,023 m (-0.18 %) | 1,940 m (-4.3 %) | 1,923 m (-5.1 %) | 7 / 8 |
| Cesaroni K650 | 1,997 / 1,997 | 3.0 | 1,934 | 1,936 m (+0.09 %) | 1,957 m (+1.2 %) | 1,932 m (-0.1 %) | 8 / 7 |
| Animal Motor Works K710 | 1,791 / 1,791 | 2.6 | 1,672 | 1,669 m (-0.18 %) | 1,682 m (+0.6 %) | 1,666 m (-0.4 %) | 9 / 9 |
| Cesaroni K400 | 1,595 / 1,595 | 4.0 | 1,465 | 1,462 m (-0.21 %) | 1,473 m (+0.5 %) | 1,459 m (-0.4 %) | 10 / 10 |
| AeroTech K400C | 1,307 / 1,307 | 3.2 | 1,152 | 1,149 m (-0.28 %) | 1,156 m (+0.3 %) | 1,147 m (-0.4 %) | 11 / 11 |
| Cesaroni K360 | 1,280 / 1,280 | 3.5 | 1,107 | 1,104 m (-0.30 %) | 1,109 m (+0.2 %) | 1,102 m (-0.4 %) | 12 / 12 |

* **On the same curve and drag every motor agrees within 0.3 %**, from a 1.1 km K to a 5 km M. The flight mechanics (thrust, burning mass, rail, gravity, the integration) are not where the programs differ.
* **The motor finder ranks them as OpenRocket does.** The one swap is K650 and K828FJ, which are 4 % apart: Apogee's K828FJ file (RocketPy's copy of the certification data) carries 2,072 N·s, OpenRocket's 2,160 N·s. Two sources for one certified motor differ by 4 %, which is a useful reminder that a thrust curve is itself an uncertain input.
* **Apogee's own drag puts the M650W 9.9 % above OpenRocket**, against 0.2 to 3.6 % for the rest. The last column explains it: keep the base drag while the motor burns, as OpenRocket does, and the M650W comes within 0.7 %. Apogee removes the part of the base area the motor's exhaust fills ([`aerodynamics.md`](aerodynamics.md)), and the M650W burns for 9.4 s, longer than any other motor here, so the choice matters most for it. That is why the finder flags its thrust-to-weight but does not distrust its apogee: the two programs disagree about one documented modelling choice, not about the flight.

### Stability through the flight against OpenRocket

OpenRocket writes its stability margin (CP − CG in calibres, with its own Barrowman CP at the flight's Mach number and its own burning CG) at every step. `apogee stability` computes the same quantity independently. For the same twelve flights, Apogee / OpenRocket, from rail exit until the airspeed falls below 15 m/s near apogee:

| Motor | Rail exit [cal] | Burnout [cal] | Minimum [cal] | Largest gap [cal] |
|---|--:|--:|--:|--:|
| AeroTech M650W | 2.51 / 2.53 | 4.35 / 4.36 | 2.53 / 2.54 | 0.10 |
| Cesaroni M1670 | 2.38 / 2.42 | 4.56 / 4.51 | 2.42 / 2.45 | 0.22 |
| AeroTech L2200G | 2.37 / 2.50 | 4.30 / 4.39 | 2.44 / 2.56 | 0.19 |
| Cesaroni L851 | 2.45 / 2.48 | 4.29 / 4.38 | 2.48 / 2.49 | 0.10 |
| AeroTech K1000T | 3.11 / 3.12 | 4.25 / 4.29 | 3.15 / 3.12 | 0.05 |
| Cesaroni K260 | 3.74 / 3.76 | 4.90 / 4.90 | 3.76 / 3.78 | 0.01 |
| AeroTech K828FJ | 3.66 / 3.73 | 4.97 / 4.99 | 3.72 / 3.74 | 0.05 |
| Cesaroni K650 | 3.96 / 4.00 | 5.09 / 5.12 | 4.01 / 4.03 | 0.03 |
| Animal Motor Works K710 | 3.87 / 3.91 | 4.76 / 4.77 | 3.92 / 3.95 | 0.02 |
| Cesaroni K400 | 4.02 / 4.05 | 5.09 / 5.09 | 4.05 / 4.07 | 0.01 |
| AeroTech K400C | 4.32 / 4.35 | 4.89 / 4.89 | 4.35 / 4.35 | 0.00 |
| Cesaroni K360 | 4.21 / 4.39 | 5.13 / 5.21 | 4.24 / 4.42 | 0.15 |

The margin is within 0.22 calibres through the whole ascent on every motor, and within 0.05 at burnout on nine of the twelve. Most of what is left is the motor data, not the aerodynamics. The two programs' files disagree on some motors' lengths: Cesaroni's K360 is 236 mm long in Apogee's `.eng` file and 329 mm in OpenRocket's database, AeroTech's L2200G 665 mm against 681 mm. With the aft ends held at the same overhang, a shorter motor puts its mass further aft, which moves the loaded CG 19 mm (K360) and 12 mm (L2200G) and the margin by 0.18 and 0.13 calibres, exactly the gaps off the rail. The M1670's 0.22 is in the transonic region, where both programs blend the fin lift slope between subsonic and supersonic theory and the blends differ. No verdict changes: every flight is *stable* in both.

### Error budget against Monte Carlo

`apogee dispersion --budget` moves each uncertain input by one standard deviation on its own (17 flights) and adds the effects in quadrature, the linear uncertainty budget of the GUM (JCGM 100:2008, §5.1). A Monte Carlo run makes no such assumption, so the two checking each other tests both the budget's linearity and the Monte Carlo's statistics. A 1,000-flight run of the documented case:

Kestrel, 4 m/s west wind, default scatter. Budget: 17 flights, 4 s. Monte Carlo: 1,000 flights (seed 2026), 246 s.

| | Error budget | Monte Carlo | Monte Carlo 95 % interval |
|---|--:|--:|--:|
| Apogee 1σ [m] | 218 | 214 | 205 to 224 |
| Landing distance 1σ [m] | 540 | 547 | 523 to 571 |
| 95 % ellipse, long axis [m] | 2,651 | 2,760 | |
| 95 % ellipse, short axis [m] | 2,644 | 2,606 | |
| 95 % ellipse, centre [m E] | 2,072 | 2,007 | |
| Mean apogee vs nominal [m] | 4,924 | 4,929 | |

Each input's 1σ effect: the budget's ±1σ difference against the least-squares slope fitted to the Monte Carlo flights.

| Input | ±1σ | Apogee, budget [m] | Apogee, fitted [m] | Landing east, budget [m] | fitted [m] | Landing north, budget [m] | fitted [m] |
|---|--:|--:|--:|--:|--:|--:|--:|
| Wind speed | ±1 m/s | -8 | -7 | +529 | +506 | +0 | -16 |
| Wind direction | ±15° | +0 | -0 | -0 | -7 | -536 | -533 |
| Rail tilt | ±0.5° | +0 | +0 | -0 | -2 | +75 | +81 |
| Rail heading | ±5° | +0 | +0 | +0 | +0 | +0 | -0 |
| Airframe mass | ±2 % | -17 | -17 | -30 | -27 | -0 | -7 |
| Motor impulse | ±3 % | +150 | +150 | +64 | +62 | +0 | -11 |
| Drag | ±5 % | -157 | -157 | -55 | -52 | -0 | +0 |
| Parachute Cd | ±5 % | +0 | +0 | +60 | +55 | +0 | -1 |

The budget's 95 % ellipse holds 94.5 % of the Monte Carlo landings.

* **The spreads agree.** Apogee 1σ 218 m from the budget against 214 m from 1,000 flights, landing distance 540 against 547 m, both inside the Monte Carlo's own 95 % sampling interval.
* **Every input's effect agrees with the slope a least-squares fit finds in the Monte Carlo flights**: drag −157 m against −157 m, impulse +150 against +150, wind direction −536 m against −533 m. The flight responds linearly over ±1σ, so 17 flights give the same answer as 1,000.
* **The one non-linear effect is visible and expected.** The Monte Carlo's landings are centred 65 m nearer the pad than the nominal landing: turning the wind by an angle θ shortens the downwind drift by a factor cos θ, and for θ with a 15° standard deviation the mean of that is 1 − σ²/2, or 3.4 % of 2,072 m, 71 m. A linear budget cannot see a second-order effect; the Monte Carlo can.
* **A 100-flight run is not enough to pin down the ellipse's shape.** With 1,000 flights the 95 % ellipse is nearly round (2.76 by 2.61 km), as the budget says. The 100-flight run in [`dispersion.md`](dispersion.md) drew 3.0 by 2.3 km, tilted to 161°: with two nearly equal axes, which one is longer and where it points is decided by sampling noise. Use `--runs 500` or more when the ellipse's orientation matters, and `--budget` to see which input to pin down first.

## Reproduce

```bash
pip install rocketpy==1.13.0 matplotlib
python validation/rocketpy_reference.py   # regenerate the reference (a few seconds)
python validation/report.py               # these tables and the figure
pytest tests/test_validation.py           # the checks that run on every commit

# OpenRocket (needs a Java 17+ JDK; downloads the 70 MB release jar once)
python validation/openrocket_reference.py # OpenRocket's numbers, ~1 min
python validation/openrocket_report.py    # the OpenRocket tables and figure
pytest tests/test_openrocket_validation.py

# The design tools (motor finder, stability, error budget)
python validation/design_report.py        # tables above, and the 1,000-flight reference (~4 min)
pytest tests/test_budget.py
```
