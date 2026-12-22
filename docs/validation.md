# Validation against RocketPy and OpenRocket

**Apogee and two independent simulators fly the same rocket and agree within a tenth of a percent on the way up.** RocketPy checks the flight mechanics on the same inputs; OpenRocket, run on the same `.ork` design, checks the mass, centre of pressure and drag models as well. This page shows both comparisons, what they do and do not prove, and where the programs differ.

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
```
