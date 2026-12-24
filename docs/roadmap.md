# Roadmap

Apogee is built one part per day. Each day is a complete, tested step that works on its own.

## Week 1 (Nov 19 – Nov 25, 2026)

- [x] **Day 1 — Foundations and atmosphere.** Package layout (`src/apogee`), `pyproject.toml`, pytest, GitHub Actions CI. 1976 US Standard Atmosphere (temperature, pressure, density, speed of sound, viscosity to 86 km), tested against published table values.
- [x] **Day 2 — The rocket.** Component model (nose cone shapes, body tube, trapezoidal fin set, motor mount, parachute) loaded from a YAML file. Mass, centre of gravity and inertia tensor, changing as propellant burns. RASP `.eng` thrust-curve loader with total-impulse check. Example rocket + motor in `examples/`.
- [x] **Day 3 — Aerodynamics.** Barrowman normal-force slopes and centre of pressure, stability margin in calibres. Drag build-up vs Mach and Reynolds number (skin friction, nose pressure, base, fins). Pitch damping moment. Tests against Barrowman worked examples.
- [x] **Day 4 — 6-DOF dynamics.** State vector (position, velocity, quaternion, body rates), forces and moments in body and world frames, launch rail constraint, wind. RK4 integrator. Tests: drag-free flight matches closed form, quaternion stays normalised, torque-free spin conserves angular momentum.
- [x] **Day 5 — Full flight.** Event detection (rail exit, burnout, apogee, deployment, landing), parachute descent, flight summary. CLI: `apogee simulate examples/rocket.yaml` writes a CSV and prints apogee, max speed, max g, rail-exit speed, landing distance. Carried from Day 3: wave drag of smooth noses (ogive, von Kármán, Haack) above Mach 0.8, since Kestrel flies transonic.
- [x] **Day 6 — Validation.** Reference flight compared with an independent simulator (apogee, time to apogee, max velocity), error table and comparison plots in `docs/validation.md`. Monte Carlo landing dispersion (wind, mass, thrust scatter). OpenRocket could not run in the build environment, so the reference is RocketPy 1.13 on the same inputs; `apogee dispersion` and `docs/dispersion.md` cover the Monte Carlo.
- [x] **Day 7 — Browser viewer and polish.** Static page that plays back a flight (trajectory, altitude/velocity plots, attitude), deployed to GitHub Pages. README screenshots, usage guide, and a row in the projects index. `apogee simulate --json` writes the playback file; the viewer lives in `viewer/` and deploys from the Viewer workflow. The projects-index row moved to the backlog (that repository is edited by hand).

## Apogee v2: airbrakes and a cinematic viewer (Nov 26, 2026)

- [x] **Active airbrakes.** `airbrakes` part and `flight_computer` section in rocket files; panel drag and a rate-limited servo in the 6-DOF model; noisy barometer and accelerometer, a Kalman filter, in-flight drag learning and a predictive controller (`apogee.avionics`, `apogee.control`); `apogee simulate --target`, `--no-airbrakes`; `apogee airbrakes` Monte Carlo study; Kestrel AB example; `docs/airbrakes.md`.
- [x] **Cinematic viewer.** three.js scene: the rocket modelled from its outline with airbrake panels, exhaust plume, smoke trail drifting with the wind, drogue and main canopies, procedural terrain, day and dusk skies; directed, chase, ground-tracking and orbit cameras; target-apogee halo, airbrake HUD and plot; 2D fallback without WebGL. The page opens on Kestrel AB.

## Apogee v2 — from Dec 19, 2026

A second week that turns the simulator into a design tool: pick a motor, check stability through the whole flight, map where the rocket comes down, cross-check against OpenRocket, and give the viewer a mission-control flow. Each day is roughly two of week 1's days.

- [x] **Day 1 — Motor database and motor finder.** Bundled catalogue of certified thrust curves (provenance in `src/apogee/data/motors/README.md`) plus your own folders (`APOGEE_MOTOR_PATH`, `--motor-dir`); `motor: {name: Cesaroni M1670}` in rocket files; `apogee motors` search and filter (class, diameter, maker, "fits this rocket"); `apogee pick` flies every motor that fits the mount and ranks them by apogee or closeness to a target, with safety checks (liftoff thrust-to-weight, rail-exit speed, stability, Mach limit) and sources.
- [x] **Day 2a — Stability through the flight.** Static margin from the Mach-dependent CP and the burning CG at every step, plus the margin at the flight's own angle of attack; max dynamic pressure, margin at rail exit, minimum margin and when; `apogee stability` with a margin trace and CSV; the summary from `apogee simulate` and `apogee pick` uses it; series written to the playback file (`stability`). Method and validation in `docs/stability.md`.
- [x] **Day 2b — Stability in the viewer.** A stability strip in the cinematic and 2D views: CG and CP markers on the rocket outline moving through the burn, margin vs time with the window and verdict, and the crosswind moment off the rail called out; screenshot review at 375 and 1440 px in both themes.
- [x] **Day 3 — Landing-zone map.** Monte Carlo upgrade: wind that varies with height (power law plus a layered profile from a file), launch-angle into the wind, 1/2/3-sigma ellipses and a landing-probability grid, `apogee dispersion --map` writing a JSON the viewer reads; per-run apogee and drift tables; recovery checks (field boundary from a polygon file, distance to the boundary at 95 %).
- [x] **Day 4 — Landing map in the viewer.** A range-map view drawn for the subject: field boundary, ellipses, every landing as a dot, wind rose, pad and recovery-walk distance; hover and keyboard focus on runs; link from a landing dot to replaying that flight in 3D.
- [x] **Day 5a — OpenRocket import.** Read `.ork` files (zipped, gzipped or plain XML) into Apogee's rocket model, so an OpenRocket design flies without retyping: `apogee import` writes a YAML file with notes on anything approximated, and every command reads `.ork` directly. Kestrel rebuilt in OpenRocket (`examples/kestrel.ork`) imports to the same rocket. Mapping and limits in `docs/openrocket.md`.
- [x] **Day 5b — OpenRocket cross-check.** OpenRocket 23.09 itself run headless (`validation/openrocket_reference.py`) on Kestrel and two of its own example designs: mass, CG, CP, CNα and drag from Mach 0.05 to 2.5, and the flights. Fin edge shapes (`cross_section`), `drag_curve` tables that replace the build-up, RockSim `.rse` thrust curves, and motors saved beside an `.ork` (OpenRocket stores only a motor's name, not its curve). Two importer bugs fixed (stale `auto` radii, a dropped stage override). Weathercocking gap settled: Apogee and OpenRocket agree; RocketPy is the outlier. Tables in `docs/validation.md`.
- [x] **Day 6 — Mission-control viewer flow.** A landing screen that explains the project in seconds and plays a flight; a design panel (motor picker, target apogee, wind) that re-flies in the browser from precomputed runs; phone layout from 375 px; light and dark themes; calm motion and reduced-motion support. Built as `apogee explore` (motor × wind × target grid flown in parallel, `designs.json` manifest with the motor-finder checks), an intro card over the 3D view, the design strip (thrust-curve sparklines, out-of-reach marks, a one-line verdict, shareable `?motor=&wind=&target=` links) and an "every motor, this wind" reach chart; the strip folds to one line on phones.
- [x] **Day 7 — Validation and release.** Validation tables for the motor finder, stability and dispersion; README with new screenshots and a usage guide; v2.0.0 release notes. OpenRocket 23.09 flew Kestrel on all twelve motors the finder flies (apogee within 0.3 % on the same curve and drag, same ranking; margin within 0.22 cal through every ascent); `apogee dispersion --budget`, a linear error budget checked input by input against a 1,000-flight Monte Carlo run; `docs/usage.md`; `CHANGELOG.md`.

## Backlog

- [ ] Field boundaries in latitude and longitude (GeoJSON or KML from a mapping tool) converted to metres from a surveyed pad position; today the boundary is given in metres east and north of the pad.

- [ ] Add Apogee to the projects index in Haneet10/Public, linking the repo and the live viewer.

- [ ] Airbrake realism: barometer position error near Mach 1, non-standard atmosphere, servo dynamics and backlash (see `docs/airbrakes.md`, "What it leaves out").

- [ ] Launch lugs and rail buttons as drag (OpenRocket gives a model rocket's lug 6 % of its Cd; see `docs/validation.md`).

- [ ] Supersonic fin lift: compare Apogee's linear theory with OpenRocket's third-order method against wind-tunnel data and pick one (20 % apart at Mach 1.5).

- [ ] Motor data differences between sources: Apogee's K360 and L2200G files give shorter motors than OpenRocket's database (236 vs 329 mm, 665 vs 681 mm) and its K828FJ 4 % less impulse; check the manufacturers' sheets and correct the bundled files.

- [ ] Trace the 7 mm CG offset on OpenRocket's dual-deploy example (stage mass override placement).
