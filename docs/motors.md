# Motors: the catalogue and the motor finder

Choosing a motor is the first real decision for any rocket: too little and it barely clears the rail, too much and it breaks the field's altitude limit or the airframe. Apogee carries a catalogue of certified motors and can fly every one that fits your rocket, so the choice comes with numbers attached.

## The catalogue

```bash
apogee motors                       # everything, smallest impulse first
apogee motors --class L             # one impulse class (or several: --class K L)
apogee motors cesaroni --diameter 54
apogee motors --fits my_rocket.yaml # only motors that go in your motor mount
apogee motor L2200G                 # one motor in detail, with its thrust curve
```

Sixteen motors ship with Apogee: K to M class in 54, 75 and 98 mm cases from Cesaroni, AeroTech and Animal Motor Works. The thrust curves are the manufacturers' certification data as published on thrustcurve.org, taken unchanged from RocketPy's data folder (MIT licence); provenance is in [`src/apogee/data/motors/README.md`](../src/apogee/data/motors/README.md).

Add your own `.eng` files without touching the package: put them in a folder and set `APOGEE_MOTOR_PATH` (several folders separated by `:`, or `;` on Windows), or pass `--motor-dir DIR` to any command. A file that cannot be read is skipped with a warning rather than stopping the rest.

Motors are found by the name people use: the impulse letter and average thrust (`M1670`), with the propellant suffix if it has one (`K1000T`), optionally with the maker (`Cesaroni M1670`, `CTI M1670`, `AeroTech L2200G`). An exact short name wins over a longer one that contains it (`K400` is Cesaroni's, `K400C` AeroTech's); a name that picks out several motors, or none, gets the list or the closest names back.

In a rocket file, name the motor instead of pointing at a file:

```yaml
motor:
  name: Cesaroni M1670   # anything `apogee motor` accepts
  overhang: 15mm
# or simply
motor: AeroTech L2200G
```

## Does it fit?

The motor sits in the inner tube marked `motor_mount: true` (or the only inner tube), its aft end `overhang` behind the mount's aft end, the way a motor retainer holds it. A motor fits when

* its diameter is no larger than the mount's inside diameter (0.5 mm tolerance), and
* its length is no more than the mount's length plus the overhang.

A motor narrower than the largest standard size the mount takes (13, 18, 24, 29, 38, 54, 75, 98 mm) needs an adapter; `apogee pick` skips those unless you pass `--adapters`. The adapter's own mass is not added. A rocket file whose motor is too long still loads, with a warning, so an old design is never locked out; a motor too wide is an error.

## The motor finder

```bash
apogee pick my_rocket.yaml
apogee pick my_rocket.yaml --target 3000 --wind 6 --adapters
apogee pick --class L M --ceiling 18000ft --csv picks.csv
```

`apogee pick` swaps each motor into the rocket (same overhang, so heavier and longer motors move the CG exactly as they would on the pad), flies the full 6-DOF simulation with the airbrakes stowed, and ranks the results: highest apogee first, or closest to `--target`. Flights run in parallel, one per CPU core up to eight; sixteen motors take about four seconds.

For Kestrel (75 mm mount, 815 mm of room):

```
   Motor               Ø  Impulse  Apogee  Mach   Max  Off rail   T/W  Margin  Drift
                    [mm]    [N·s]     [m]         [g]     [m/s]         [cal]    [m]
─  ───────────────  ────  ───────  ──────  ────  ────  ────────  ────  ──────  ─────
!  AeroTech M650W     75    6,006   5,475  1.16  11.5      32.5   4.9    2.51      0
→  Cesaroni M1670     75    6,026   4,857  1.52  19.2      40.5  14.4    2.38      0
   AeroTech L2200G    75    5,104   4,104  1.40  31.7      48.6  20.7    2.39      0
   Cesaroni L851      75    3,679   3,226  1.01  10.0      28.4   9.1    2.45      0
   AeroTech K1000T    75    2,497   2,302  0.82  13.5      35.4  12.3    3.11      0
```

The M650W and M1670 carry the same impulse, yet the long, slow M650W goes 600 m higher: it spends its energy at lower speed, where drag is far smaller (Mach 1.16 at most against 1.52). It also only just clears the thrust-to-weight advice, which is why it is flagged and the M1670 gets the arrow.

### Checks

| Check | Fails | Warns | Source |
|---|---|---|---|
| Liftoff thrust-to-weight (average thrust ÷ loaded weight) | below 3 | below 5 | NAR High Power Rocket Safety Code, rule 8 ("Size"): the rocket may weigh no more than one third of the motors' certified average thrust. 5:1 is the usual advice for a clean departure. |
| Rail-exit speed | | below 15.8 m/s | NASA Student Launch handbook: at least 52 ft/s off the rail, so the fins have airflow to correct a gust. |
| Stability | margin below 0 | below 1 calibre | Static margin through the flight, see [`stability.md`](stability.md). |
| Mach | | above the drag model's limit for the nose shape | [`aerodynamics.md`](aerodynamics.md) |
| Ceiling | above `--ceiling` | | Your field's waiver. |

Motors that fail a check always rank below those that pass. `--csv` writes every flight's numbers (apogee, time to apogee, Mach, g, rail-exit speed, thrust-to-weight, liftoff mass, margins, drift, status and notes).

## Validation

* Every bundled curve whose file name carries the certified total impulse (Cesaroni and AMW: `Cesaroni_1281K360-13A` is 1,281 N·s) integrates to it within 1 %, and every curve's impulse letter agrees with its designation, except AeroTech's M1939W, which integrates to 10,369 N·s, just past the M limit of 10,240 N·s, and is reported as class N with a warning (`tests/test_motors.py`).
* Swapping the M1670 back into Kestrel through the finder reproduces the plain `apogee simulate` flight to 10⁻⁹ (`tests/test_pick.py`).
* Every motor in the catalogue is either flown or rejected with a reason; with a target the order is by miss distance, and a ceiling fails exactly the flights above it.
