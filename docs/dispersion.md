# Landing dispersion (Monte Carlo)

**Where will it come down?** One simulated flight gives one landing point, but no launch goes exactly to plan. `apogee dispersion` flies the rocket a hundred times with the wind, the rail, the build and the motor each a little different, and tells you how big a field you need.

![Landing points of 300 scattered Kestrel flights in a 4 m/s west wind, with the 95 % ellipse](img/dispersion.png)

## Quick start

```bash
apogee dispersion --wind 4
```

```
Kestrel  ·  CTI M1670-BS
5 m rail, vertical  ·  wind 4 m/s from W (270°)  ·  pad at sea level
Scatter (1σ): wind ±1 m/s, ±15°  ·  rail ±0.5°, ±5°  ·  mass ±2 %  ·  impulse ±3 %  ·  drag ±5 %  ·  parachute Cd ±5 %

100 flights, seed 1, 48 s

                         Nominal   Mean   1σ    5 %   95 %
────────────────  ─────  ───────  ─────  ───  ─────  ─────
Apogee            [m]      4,841  4,907  222  4,584  5,274
Max speed         [m/s]      513    516   16    490    540
Off the rail      [m/s]     40.5   40.5  0.6   39.5   41.5
Landing distance  [m]      2,045  2,004  493  1,181  2,721
Landing speed     [m/s]      5.3    5.3  0.1    5.0    5.5

Landing zone  95 % ellipse centred 1,920 m E of the pad
              2,961 m long (axis bearing 161°) by 2,244 m wide; it holds 94 % of these flights
Recovery      95 % of flights land within 2,721 m of the pad

Wrote 100 flights to kestrel-dispersion.csv
```

The nominal column is the flight with every input as written. The rest describe the scattered flights: their mean, standard deviation and the range that holds the middle 90 %. Flights run in parallel, one per CPU core; the same `--seed` always gives the same flights.

For Kestrel the take-away is plain: in a 4 m/s wind, plan for recovery anywhere up to 2.7 km downwind, and expect the apogee anywhere from about 250 m below the prediction to 430 m above it. Most of that apogee spread comes from the ±5 % drag uncertainty, which is why a real flight is the best way to pin down a rocket's Cd.

## Options

Launch conditions take the same flags as `apogee simulate` (`--rail`, `--tilt`, `--heading`, `--wind`, `--wind-from`, `--elevation`). The rest:

| Flag | Default | What it scatters (one standard deviation) |
|---|--:|---|
| `--runs N` | 100 | number of scattered flights |
| `--seed N` | 1 | random seed |
| `--wind-scatter` | 1 m/s | wind speed at 10 m |
| `--wind-from-scatter` | 15° | wind direction |
| `--tilt-scatter` | 0.5° | rail angle from vertical, as set up on the pad |
| `--heading-scatter` | 5° | direction the rail leans |
| `--mass-scatter` | 2 % | airframe mass (and inertia), motor excluded |
| `--impulse-scatter` | 3 % | motor total impulse, at the same burn time |
| `--drag-scatter` | 5 % | zero-lift drag coefficient |
| `--chute-scatter` | 5 % | parachute drag coefficients |
| `--workers N` | CPU count, up to 8 | parallel processes |
| `--dt S` | 0.02 | 6-DOF time step |
| `-o CSV` | `<rocket>-dispersion.csv` | one row per flight: every input, then apogee, speeds, landing point and where it was at apogee; `none` to skip |
| `--wind-profile CSV` | | a layered wind (height, speed, direction rows) instead of `--wind`/`--wind-from`; the scatter scales and turns the whole profile |
| `--into-wind` | | lean the rail by `--tilt` toward where the wind comes from |
| `--field FILE` | | recovery field boundary; adds the field check below |
| `--map JSON` | | write the landing map for the viewer (every run with its flight path, 1/2/3σ ellipses, probability grid, wind profile, field) |
| `--replays DIR` | | with `--map`, also write every flight as a viewer playback file (`DIR/run-007.json`, about 100 kB each) so any landing on the map replays in 3D |
| `--table [N]` | 10 | list the N farthest landings with apogee, drift at apogee and the inputs that sent them there (`0` lists every run) |

Set any scatter to 0 to hold that input fixed, for example `--wind-scatter 0 --wind-from-scatter 0` to see what the build tolerances alone do.

From Python:

```python
from apogee import LaunchSite, Scatter, Wind, load_rocket, monte_carlo

d = monte_carlo(load_rocket("examples/rocket.yaml"),
                LaunchSite(wind=Wind(speed=4.0, direction=270)),
                runs=200, scatter=Scatter(wind_speed=2.0))
d.apogee            # NumPy array, one apogee per flight [m]
d.ellipse(0.95)     # centre, semi-axes and bearing of the landing ellipse
d.radius(0.95)      # recovery radius around the pad [m]
d.write_csv("dispersion.csv")
```

## The landing-zone map

A single wind at 10 m understates drift: the wind aloft is usually stronger and turns with height, and the rocket spends most of its descent up there. Give Apogee the profile, the field, and ask for the map:

```bash
apogee dispersion --wind-profile examples/winds-aloft.csv --field examples/sod-farm.csv \
                  --runs 200 --map landing.json --table 5
```

```
Kestrel  ·  CTI M1670-BS
5 m rail, vertical  ·  wind profile, 8 layers: 4.0 m/s from W at 10 m, 16.0 m/s from NW at 5,000 m  ·  pad at sea level
...
Ellipse  Expected  Length  Width  Axis  Holds
              [%]     [m]    [m]   [°]    [%]
───────  ────────  ──────  ─────  ────  ─────
1σ           39.3   1,723  1,391     8     39
2σ           86.5   3,445  2,782     8     85
3σ           98.9   5,168  4,173     8     98

Sod farm  1,859.0 ha, 7 corners
  Inside       94.0 % of landings
  Margin       more than 5 % land outside; the 95th percentile is 52 m beyond the boundary
  3σ ellipse   crosses the boundary
  Try          lean the rail into the wind (--tilt 3 --into-wind), a smaller drogue (faster descent) or a lower main deployment
```

**Wind profile.** A CSV of layers, heights above the pad, direction the wind blows *from*; units can be metres or feet (`height_ft`) and m/s or knots (`speed_kt`), so a winds-aloft forecast goes in as it is printed:

```
height_m, speed_m_s, direction_deg
10,    4.0, 260
1000,  10.0, 282
5000,  16.0, 300
```

Between layers Apogee interpolates the east and north components, so the wind veers smoothly (350° to 10° turns through north, not the long way round). Above the top layer the top wind holds; below the lowest it falls to calm at the ground by the same 1/7 power law as the plain `--wind`. In a Monte Carlo run each draw scales the whole profile by its wind-speed draw and turns it by its direction draw, so the shape of the forecast is kept.

**Leaning into the wind.** `--tilt 3 --into-wind` leans the rail 3° toward where the wind comes from. The rocket weathercocks into the wind anyway, so a small upwind lean mostly trades a little apogee for less drift. For Kestrel in a 4 m/s west wind it brings the landing centre from 2,005 m to 1,585 m east.

**Sigma ellipses.** In two dimensions the k-sigma ellipse (Mahalanobis radius k) holds 1 − exp(−k²/2) of a normal scatter: **39.3 % at 1σ, 86.5 % at 2σ, 98.9 % at 3σ**, not the 68/95/99.7 % of one dimension. The table prints both what each ellipse should hold and what it actually holds of the simulated landings, a direct check on the normal assumption.

**Probability grid.** The map holds the probability of landing in each square cell, from a Gaussian kernel density estimate of the landings with Scott's bandwidth matrix H = n^(−1/3) Σ (D. W. Scott, *Multivariate Density Estimation*, 2nd ed., 2015, §6.3), integrated over each cell with a 3 × 3 midpoint rule. The cell size is picked so about 48 cells span the scatter, rounded to 1, 2 or 5 × 10ⁿ m.

**Field check.** The boundary is a polygon of corners in metres east and north of the pad: a CSV with `east, north` columns, or JSON `{"name": ..., "boundary": [[east, north], ...]}`. Every landing gets a signed distance to the boundary (positive inside; even-odd ray casting for inside, nearest segment for the distance). The report gives the share inside, the distance 95 % of landings keep from the edge (the 5th percentile of signed distance; negative when more than 5 % land outside), and whether the whole 3σ ellipse fits.

**Map file.** `--map` writes JSON with `format: "apogee-dispersion"`: the rocket and site (with the wind profile sampled from the ground to 3 km or the top layer), seed and scatter, the nominal landing, percentile statistics for apogee, landing distance, drift at apogee and landing speed, the three ellipses (with the share each holds), the grid (`east0`, `north0`, `cell`, `rows`, `cols`, `p` row by row from the south), every run's inputs and results, and the field with its check. Since version 2 each run (and the nominal flight) also carries `track`, its path thinned to about 40 points evenly spaced along the distance flown (apogee and the landing always kept), in whole metres east, north and up, and with `--replays` a `replay` path to its playback file, relative to the map. About 110 kB for 100 runs. The viewer reads versions 1 and 2.

**Replays.** A replay is the same flight that put the dot on the map, not a look-alike: `apogee.montecarlo.fly_sample(rocket, site, sample)` flies one draw with its own perturbed rocket, its scaled and turned wind, and sensor noise seeded by its run number, and the test suite checks it lands on the same point to 10⁻⁹ m. `monte_carlo(..., playbacks=True)` keeps every flight's playback document while it flies, so writing replays costs no second pass.

From Python:

```python
from apogee.environment import load_wind_profile
from apogee.landing import dispersion_map, landing_grid, load_field, sigma_ellipses

site = LaunchSite(wind=load_wind_profile("examples/winds-aloft.csv"))
d = monte_carlo(kestrel, site, runs=200)
ok = d.landed
one, two, three = sigma_ellipses(d.east[ok], d.north[ok])
check = load_field("examples/sod-farm.csv").check(d.east[ok], d.north[ok])
check.inside_fraction, check.distance_95, check.fits_3_sigma
```

## For engineers

**Sampling.** Each input is drawn from an independent normal distribution around its nominal value. All draws are made up front from one seeded NumPy generator, so results do not depend on the number of worker processes. Multipliers are clipped to 0.5-1.5 and the wind speed to zero or more. A tilt draw below zero leans the rail the other way (heading + 180°).

**Perturbing the rocket.** `Rocket.perturbed()` returns a copy with the airframe's mass and both moments of inertia scaled (CG unchanged), the thrust curve scaled (so total impulse changes at the same burn time and propellant mass), the zero-lift drag coefficient scaled, and every canopy's Cd scaled.

**Default scatter.** The values follow the stochastic 6-DOF study of Box, Bishop and Hunt, "Stochastic six-degree-of-freedom flight simulator for passively controlled high-power rockets", *Journal of Aerospace Engineering* 24(1), 2011: wind speed and direction are the dominant landing-point uncertainty; impulse spread reflects motor certification testing (NFPA 1127), and 5 % on Cd reflects the typical gap between a drag build-up and a flown rocket.

**Landing ellipse.** For landing points with sample covariance Σ, the ellipse xᵀΣ⁻¹x = k² with k² = −2 ln(1 − p), the chi-squared quantile with two degrees of freedom, holds a fraction p of a bivariate normal population. Its semi-axes are k√λ along the eigenvectors of Σ. The report also states the share of the simulated flights the ellipse actually holds, a direct check of the normal assumption, and the empirical 95th-percentile distance from the pad, which needs no assumption at all.

**Time step.** Scattered flights use a 0.02 s step for the 6-DOF ascent and 0.25 s under the parachutes. Against the 0.01 s default this moves Kestrel's apogee by 0.3 m and its landing point by under 1 m, far below the scatter.

**Validation.**

| Check | Result |
|---|---|
| Ellipse of 50,000 points from a known rotated Gaussian (σ 300 m × 100 m, axis 30°) | semi-axes within 1 %, bearing within 0.5°, holds 95.0 % |
| Coverage at p = 0.5, 0.9, 0.99 | within 0.6 % of p |
| Drawn inputs, 20,000 samples | means and standard deviations within 2 % of the requested values |
| Zero scatter | every flight repeats the nominal flight exactly |
| Same seed, 1 or 2 worker processes | identical flights |
| More drag, less apogee; less drag, more | holds |

| Sigma ellipses on 40,000 points from a correlated Gaussian | each holds its 1 − exp(−k²/2) share within 1 % |
| Probability grid on 3,000 points from a known normal, 25 m cells | sums to 1 within 1 %; mean within 10 m; peak cell within −20 %/+5 % of the exact density (the kernel widens it slightly) |
| Wind profile, 350° to 10° | interpolates through north |
| One layer at 1,000 m against the plain power-law wind | identical below the layer |
| Field distances on a square and an L-shaped field | exact to the metre; concave corner handled |
| Example winds aloft against the same surface wind alone | drifts more than 30 % further |

Tests: [`tests/test_montecarlo.py`](../tests/test_montecarlo.py), [`tests/test_landing.py`](../tests/test_landing.py).
