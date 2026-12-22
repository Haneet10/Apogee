# Stability through the flight

A rocket is statically stable when its centre of pressure (CP), where the aerodynamic forces act, sits behind its centre of gravity (CG). The distance between them in body diameters is the **static margin**, in calibres. `apogee rocket` and `apogee aero` print it on the pad. In flight both points move, so `apogee stability` follows them for the whole ascent.

```bash
apogee stability                       # Kestrel, calm
apogee stability my_rocket.yaml --wind 8
apogee stability --motor L2200G        # the same airframe on another motor
apogee stability --csv margin.csv      # every step
```

```
                       Time  Mach  AoA     CG     CP  Margin  with AoA
                        [s]        [°]   [mm]   [mm]   [cal]     [cal]
────────────────────  ─────  ────  ───  ─────  ─────  ──────  ────────
Liftoff                0.00  0.00  0.0  1,757  1,990    2.28      2.28
Rail exit              0.32  0.12  0.0  1,748  1,990    2.38      2.38
Max dynamic pressure   3.26  1.53  0.0  1,605  2,063    4.49      4.49
Burnout                3.90  1.46  0.0  1,599  2,064    4.56      4.56
Apogee                27.69  0.00  0.0  1,599  1,990    3.83      3.83
```

`apogee simulate` prints the headline (`Stability  2.38 cal off the rail, at least 2.38 cal in flight (stable)`), `apogee pick` ranks motors with it, and the playback file carries the whole trace for the viewer.

## What moves

* **The CG** moves forward as propellant burns: the motor sits at the tail, so losing its propellant shifts the balance point towards the nose (158 mm on Kestrel, 1.5 calibres). The CG at each step is the rocket's mass model at that time after ignition, exactly as the 6-DOF solver uses it.
* **The CP** moves with Mach number: Barrowman's fin lift slope changes through the transonic region (Diederich's correction below Mach 1, Ackeret and Bonney above 1.5, a blend between), which moves the fins' share of the lift. The static CP is tabulated over the flight's Mach range at 120 points and interpolated.
* **At angle of attack** the body's own cross-flow lift (Galejs' term, `K · A_plan/A_ref · sin²α`) acts near the planform centroid, well ahead of the fins, and pulls the CP forward. The *with AoA* column uses the flight's real angle of attack: the angle between the rocket's axis and the air-relative velocity, wind included.

## The verdict

The verdict uses the static margin (CP at zero angle of attack, at the flight's Mach and CG), the quantity rocketry rules are written in. It counts from rail exit (on the rail the rocket is held straight) until the airspeed falls back below 15 m/s near apogee, where no airflow is left to act on any margin.

| Verdict | When |
|---|---|
| unstable | the margin goes below 0 |
| marginal | the margin goes below 1 calibre (the usual 1 to 2 calibre guidance; Barrowman 1967, NAR and Tripoli) |
| overstable | above 3 calibres at rail exit: the rocket weathercocks hard into any crosswind |
| stable | otherwise |

In a crosswind the moment just off the rail matters most: the rocket is slow, so the wind makes a large angle with its path. Kestrel in an 8 m/s wind leaves the rail at 40 m/s and 10°, and body lift pulls the margin with angle of attack down to 0.31 calibres for that instant. The verdict stays *stable* (the static margin is 2.38) but adds a note, because a longer rail or a faster motor shortens that moment.

## Validation (`tests/test_stability.py`)

* CG at every step equals the mass model's CG at that time (10⁻⁹ m); CG travel equals liftoff minus burnout CG.
* Static margin equals `Aerodynamics.stability_margin(t, mach)` at the same instants within 0.005 calibres (the CP table's interpolation error).
* Vertical flight in calm air has no angle of attack, so both margins agree.
* In a crosswind the angle of attack at rail exit matches the velocity triangle `atan(wind / climb speed)` within 0.6°, with the wind taken from the power-law profile at rail height.
* Angle of attack always lowers the margin (body lift acts ahead of the CG); max dynamic pressure falls at max speed.
* The verdict thresholds are checked on synthetic traces, including that a negative margin while still on the rail does not count.

## References

* J. S. Barrowman, *The Practical Calculation of the Aerodynamic Characteristics of Slender Finned Vehicles*, M.S. thesis, Catholic University of America, 1967.
* S. Niskanen, *Development of an Open Source Model Rocket Simulation Software*, M.Sc. thesis, Helsinki University of Technology, 2009 (OpenRocket technical documentation), §3.2 on body lift and CP at angle of attack.
* NASA Student Launch handbook (static margin of at least 2.0 at rail exit for that competition; Apogee uses the general 1-calibre floor).
