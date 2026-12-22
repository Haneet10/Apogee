# OpenRocket designs

Most hobby and student rockets are designed in [OpenRocket](https://openrocket.info/).
Apogee reads its `.ork` files directly, so a design flies here without being typed in
again:

```bash
apogee import my_design.ork            # translate it and write my_design.yaml
apogee simulate my_design.ork          # or fly the .ork as it is
apogee rocket my_design.ork            # parts, mass, CG
```

`apogee import` prints what it built and what it had to approximate:

```
Kestrel  ·  from kestrel.ork (OpenRocket 23.09)
17 parts  ·  2,520 mm long  ·  102 mm across  ·  CTI M1670-BS

Imported         Value  Unit
──────────────  ──────  ────
Dry mass         5.731    kg
Dry CG           1,392    mm
Liftoff mass    10.962    kg
Liftoff CG       1,757    mm
CP at Mach 0.3   1,992    mm
Static margin     2.31   cal

Compare these with OpenRocket's own CG, CP and mass for the same design.

Wrote kestrel.yaml. Fly it with:  apogee simulate kestrel.yaml
```

The YAML file it writes is an ordinary Apogee rocket file (see [`rocket.md`](rocket.md)),
headed by the import notes, so you can keep editing it. Every other command reads `.ork`
files too; the notes then show up as the rocket's warnings.

## What carries over

| OpenRocket | Apogee | Notes |
|---|---|---|
| Nose cone | `nose_cone` | Haack C = 0 → von Kármán, C = 1/3 → LV-Haack, ogive, conical, ellipsoid, parabolic; other series parameters fly as the nearest shape (noted). The shoulder becomes a short tube inside the first body tube, with its cap as a bulkhead |
| Body tube | `body_tube` | length, radius (`auto` values resolved), wall, material |
| Inner tube, tube coupler | `inner_tube` | the tube holding the motor becomes the motor mount |
| Centering ring, engine block, bulkhead | `ring` / `bulkhead` | `auto` radii fit the tube they sit in and the motor mount they centre; instance counts are expanded |
| Trapezoidal fin set | `fins` | count, root, tip, span, sweep, thickness, material |
| Elliptical, freeform fin sets | `fins` | the trapezoid with the same root chord, span and planform area (noted) |
| Parachute | `parachute` | diameter, Cd (`auto` → 0.8, OpenRocket's default), packed size, deployment at apogee or an altitude; mass = override, or canopy area × surface density + line count × length × line density, as OpenRocket computes it |
| Mass component, shock cord | `mass` | shock cord mass = cord length × line density |
| Streamer | `mass` | its mass only; streamer drag is not modelled (noted) |
| Mass override on a part | `mass:` | |
| Mass override of an assembly or the whole stage | ballast `mass` | the difference from the parts' own masses, at the assembly's centre of gravity, so the total and the CG both match (noted) |
| Surface finish | `finish` | the most common finish on the rocket |
| Motor of the default configuration | `motor: {name: ...}` | from Apogee's catalogue, with its overhang. OpenRocket stores a motor by maker and designation only, not its thrust curve, so for a motor that is not in the catalogue save its `.eng` or `.rse` curve (thrustcurve.org has most) next to the `.ork`: the import finds it there and writes `motor: {file: ...}` |
| Fin cross-section | `cross_section` | rounded, square or airfoil edges, for fin pressure drag |

Automatic (`auto`) radii are resolved from the parts around them: a body tube matches the
part in front of it, a nose its first tube. The number OpenRocket writes after `auto` is
only the last value it displayed and can be stale, so it is used only as a last resort.

Positions follow OpenRocket's `axialoffset` methods: `top` (front to front), `bottom`
(aft to aft, positive moves aft), `middle` (centre to centre) and `absolute` (from the
nose tip). A part that crosses a joint between two tubes, or sits inside the nose cone,
cannot be a child of one Apogee body tube, so it is kept as its exact mass at its exact
centre of gravity in the tube that holds that point (noted). A motor tube that sticks
out of the tail is trimmed at the tail and the motor overhang grows to match.

## What it refuses, and why

- **More than one stage, side boosters, pods**: Apogee flies one airframe on one motor.
- **Transitions** (shoulders between diameters, boat tails): the aerodynamics behind the
  nose assume one diameter.
- **Single-fin sets**: Apogee's fin model is a set of 2 to 8 identical fins.
- **Launch lugs and rail buttons** are left out rather than refused: a few grams, and their
  drag is not modelled.
- **CG and Cd overrides** are ignored (noted): Apogee works both out.

## Validation

`examples/kestrel.ork` is Kestrel built part for part as an OpenRocket design.
`tests/test_openrocket.py` imports it and checks that it is the same rocket as
`examples/rocket.yaml`: the same 17 parts, liftoff, mid-burn and burnout mass and CG to
10⁻⁹, the same motor position, and the same Barrowman CP and normal-force slope at
Mach 0.3, 0.9 and 1.5. The suite also covers zipped and gzipped files, every position
method, automatic radii, parachute mass from canopy and lines, elliptical and freeform fins
(area kept), parts across joints (mass and CG kept), a stage mass override (total and CG
kept), a protruding motor tube, and each refusal.

OpenRocket itself was then run on the same designs: Kestrel and two of OpenRocket's own
examples ("A simple model rocket" and "Dual parachute deployment"; the third, "Simulation
extensions", is refused because it builds its fins from single-fin sets). Mass, CG, CP,
drag and the flights agree closely, and the comparison found and fixed two importer bugs.
Tables and the remaining differences: [`validation.md`](validation.md#validation-against-openrocket).
The example files are GPL and are not part of this repository; the reference script takes
them from the OpenRocket release.
