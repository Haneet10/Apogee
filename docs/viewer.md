# Flight viewer

The viewer plays back a simulated flight in the browser, in 3D. It is live at
**https://haneet10.github.io/Apogee/**, opening on Kestrel AB (the example rocket with
airbrakes, flying itself to a 4,400 m target in a 4 m/s west wind; **Passive** switches to
plain Kestrel), and it plays any flight you simulate yourself:

```bash
apogee simulate my_rocket.yaml --json flight.json
```

Choose **Open flight** or drop `flight.json` on the page. The file is read in your browser
with the File API; nothing is uploaded.

## What you see

| Panel | Shows |
|---|---|
| Summary strip | Apogee, max speed and Mach, peak acceleration, rail-exit speed and liftoff margin, landing distance, flight time |
| Flight (3D) | The rocket modelled from its own outline (nose profile, body sections with joint lines, fins, airbrake panels that slide out with the real deployment), on its rail on a concrete pad, over procedural terrain under a day sky (light theme) or a starry dusk (dark theme). Exhaust plume and nozzle glow under thrust; a smoke trail that grows and drifts with the wind; drogue and main canopies that ease open and sway gently; the flight path coloured by phase; the apogee, landing and pad labelled; a halo at the target apogee for airbrake flights. Cameras: **Auto** (a ground tracking camera 420 m from the pad for the launch, then a chase camera), **Chase**, **Ground** and **Orbit** (drag to orbit the whole trajectory) |
| HUD | Mission time and phase over the scene; for airbrake flights a panel gauge, the flight computer's predicted apogee and the target |
| Flight computer | Predicted apogee, airbrake extension, target and the learned drag correction at the playback time (airbrake flights only) |
| Telemetry | Altitude, speed, Mach, acceleration and downrange distance at the playback time |
| Attitude | The rocket's real outline (nose profile, body sections, fins) tilted to its pitch from vertical, with the CG and CP where they are at that moment; a canopy once a parachute is open |
| Flight data | Altitude, speed, acceleration (and airbrake extension, for airbrake flights) against time. **Auto** shows the ascent, then eases out to the whole flight after apogee; **Ascent** and **Whole flight** pin either range. Drag across a plot to scrub |
| Events | Every event with its time and altitude; select one to jump to it |
| Landing zone | A range map of a Monte Carlo batch (`apogee dispersion --map`): a survey grid in kilometres from the pad, the recovery field hatched with its name and area, the landing-probability density shaded under the 1σ, 2σ and 3σ ellipses (labelled with what each should hold), every landing as a dot (ringed in the signal colour when it falls outside the field), the nominal landing as a diamond, the pad, a north arrow, a scale bar and a wind rose of the surface winds the batch was flown in. Hover, tap or focus a landing to draw its path over the ground (climb in the signal colour, drift under the canopies in ink, apogee marked) and the walk from the pad, tagged with its distance and compass point. Beside it: the share of landings in the field, the 95 % recovery radius, the 2σ ellipse size and the apogee spread; the selected run's apogee, drift, wind, rail angle and impulse; every landing in a list, farthest first. **Replay this flight in 3D** (or double-click the dot, or `Enter`) loads that exact flight into the views above |
| Stability | A station diagram of the airframe on its side with a metre ruler: the CG marker walks forward from its loaded position (a hairline shows how far) as the propellant burns, the CP moves with Mach number, a dashed ghost ring shows where the angle of attack pulls the CP, and a dimension line gives the margin in calibres. Below it, static margin against time from ignition to apogee, with the margin at the flight's own angle of attack in the signal colour, the marginal band under 1 cal tinted, the 3 cal overstable line, rail exit, burnout and max q marked, the lowest margin labelled, and the time outside the window that counts shaded. Drag across it to scrub. Beside it: the verdict, the margin, CG and CP now, the margin off the rail, lowest, at burnout and at max q, and a plain-English note on the crosswind moment off the rail. The HUD shows the margin too. Files written before Apogee 0.2 have no stability data and the panel stays hidden |

Controls: drag the 3D view to orbit, scroll or pinch to zoom, double-click (or `R`) to reset, `C` to cycle the cameras.
`Space` plays and pauses, `←` `→` step 1 s (`Shift` for 10 s), `,` `.` jump between events,
`1`–`4` pick 1×, 4×, 16× or 64×. On the landing map, the arrow keys step through the
landings farthest first, `Enter` replays the selected one and `Escape` clears it. Playback defaults to real time. With
`prefers-reduced-motion` the page opens paused at apogee and the camera and axes move
without easing.

## Design notes

- **No build step.** ES modules served as they are. The 3D view (`cinema.js`) uses three.js
  0.170, vendored in `viewer/vendor/` (MIT licence alongside) and resolved with an import
  map. Everything in it is a pure function of playback time (smoke puffs are emitted
  along the powered path and aged, canopies open on their event times), so scrubbing
  backwards rebuilds exactly the same frame. The terrain is fractal value noise, flat for
  3.5 km around the pad so a low tracking camera sees the horizon, rising to a hazy range
  beyond. Where WebGL is missing the page falls back to the original hand-written
  orthographic line drawing (`scene.js`) on a 2D canvas.
- **Calm motion.** One `requestAnimationFrame` loop drives every view from a single clock
  and stops when nothing moves. Camera cuts blend over 1.8 s with smoothstep easing, the
  chase camera's offset eases round as the rocket turns, plot axes and attitude ease
  exponentially toward their targets instead of snapping; the plume ripples slowly at a
  steady brightness, stars do not twinkle, and the airbrake gauge moves with the panels
  as a CSS transform; text readouts refresh ten times a second rather than
  every frame; nothing blinks.
- **Plots stay cheap.** Each plot has a static canvas (grid, events, the whole series) and
  an overlay (the flown part and the cursor), so a playback frame redraws only the overlay.

## The landing map

The page fetches `flights/landing.json` (and the replays in `flights/landing/`) only when
the visitor scrolls near the map; the Pages workflow writes them with

```bash
apogee dispersion --wind-profile examples/winds-aloft.csv --field examples/sod-farm.csv \
  --runs 100 -o none --map viewer/flights/landing.json --replays viewer/flights/landing
```

**Open flight** also takes a map file; its replays then have to be opened one by one
(the browser cannot reach the files next to it). The map is drawn on two canvases: the
base (grid, density, field, ellipses, dots) is redrawn only on resize or theme change, and
the overlay (one path, the walk and the tag) fades in over 180 ms when the focus moves.
The density is the file's probability grid painted one pixel a cell and scaled up with
smoothing, shaded by the square root of probability so the tails stay visible. Pure
helpers (parsing, the wind rose bins, fitting the view, hit-testing, the facts) are in
`viewer/js/landing.js` and tested by `node --test tests/viewer`.

## The playback file

`apogee.playback.playback(flight)` builds it and `write_playback(flight, path)` writes it as
compact JSON (about 80 kB for Kestrel). Top-level keys:

| Key | Contents |
|---|---|
| `format`, `version` | `"apogee-flight"`, `1`. The viewer refuses other formats and newer versions with a message saying what to do |
| `rocket` | Name, description, motor (designation, impulse, burn time), liftoff mass and `outline`: nose profile as `[x, r]` points, body sections, fin sets, liftoff CG, CP and margin. Positions from the nose tip [m] |
| `site` | Rail length, tilt, heading, pad elevation, wind speed and direction |
| `summary` | The numbers `apogee simulate` prints |
| `events` | `name`, `time`, `altitude`, `speed`, `note` for each event |
| `phases` | Run-length `{name, start, end}`; boundaries sit on the event that caused them |
| `series` | Equal-length columns `t`, `east`, `north`, `up`, `speed`, `mach`, `acceleration_g`, `pitch` and `attitude` (body-to-world quaternions `[w, x, y, z]`); airbrake flights add `airbrakes`, the panel extension 0 to 1 |
| `airbrakes` | `null`, or for an airbrake flight: `target`, `error`, `passive_apogee` (when written by `apogee simulate`, which also flies the rocket passively), `max_mach`, `travel_time` and `log`, the flight computer's 10 Hz record (`t`, filtered `altitude` and `velocity`, `predicted_apogee` with `null` before burnout, `command`, `deployment`, `drag_factor`). `rocket.outline.airbrakes` gives the module's station and panel size. Older viewers ignore these keys |
| `stability` | The static margin from ignition to apogee on the kept samples (`t`, `cg`, `cp`, `margin`, `margin_aoa`, `alpha`), the counting `window`, `verdict` and `notes`, and the headline margins (`rail_exit`, `burnout`, `minimum`, `minimum_with_aoa`, `max_q`); see [`stability.md`](stability.md). Older viewers ignore it |

Samples are thinned by phase: at most every 0.02 s on the rail and under thrust, 0.1 s
while coasting and 0.5 s under a canopy, and the step at or nearest each event is always
kept, so the apogee and landing in the file are the simulated ones. Linear interpolation
between samples stays within 0.5 m of every RK4 step on the way up and within 1 m over the
whole flight; `tests/test_playback.py` checks this along with the spacing, phase
boundaries, outline geometry and summary.

## Deployment

`.github/workflows/pages.yml` installs the package, flies Kestrel and Kestrel AB with
`apogee simulate --wind 4 --json viewer/flights/kestrel.json` (and
`examples/kestrel-airbrakes.yaml` into `kestrel-ab.json`) and publishes `viewer/` to
GitHub Pages on every push to `main`, so the page always shows what the current solver
predicts. To work on the viewer locally:

```bash
mkdir -p viewer/flights
apogee simulate --wind 4 -o none --json viewer/flights/kestrel.json
python -m http.server -d viewer 8000     # then open http://localhost:8000
```
