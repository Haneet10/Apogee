# Changelog

Versions follow [Semantic Versioning](https://semver.org). Dates are when the version landed on `main`.

## 2.0.0 (2026-12-23)

The second week of work ("Apogee v2"), released as 2.0.0 to match; the 0.2 to 0.6 versions below were its daily steps. Apogee becomes a design tool: choose a motor, follow the stability margin through the whole flight, map where the rocket comes down, bring designs in from OpenRocket, and explore it all in the browser. Every new tool is checked against an independent result.

### Added

- **Error budget.** `apogee dispersion --budget` and `apogee.budget.error_budget` move each uncertain input by its 1σ on its own and split the apogee and landing spread between them, with a landing ellipse from the budget alone (`covariance_ellipse`). Checked against a 1,000-flight Monte Carlo run input by input.
- **Validation of the design tools** (`validation/design_report.py`, `docs/validation.md#the-design-tools`): OpenRocket 23.09 flies Kestrel on all twelve motors the finder flies (`OpenRocketReference.java` can now swap motors); the apogees agree within 0.3 % on the same curve and drag and the ranking matches; the stability margin agrees within 0.22 calibres through every ascent.
- **Usage guide** (`docs/usage.md`): one rocket from a design to launch day, one command per step.
- **Motor catalogue and finder** (0.2): sixteen certified K to M curves, your own `.eng`/`.rse` folders, `motor: {name: ...}` in rocket files, `apogee motors`, `apogee pick` with NAR thrust-to-weight, rail-exit and stability checks.
- **Stability through the flight** (0.2, 0.3): `apogee stability`, the margin from the burning CG and the Mach-dependent CP at every step, with the angle of attack; a stability strip in the viewer.
- **Landing-zone map** (0.3, 0.4): winds aloft from a file, launch into the wind, 1/2/3σ ellipses, a landing-probability grid, field boundaries, `--map`, `--replays`, and a range-map view in the viewer that replays any landing in 3D.
- **OpenRocket** (0.4, 0.5): `.ork` files fly directly or translate with `apogee import`; OpenRocket 23.09 itself is run headless as a reference for mass, CP, drag and the flights; `drag_curve` tables, fin edge `cross_section`, RockSim `.rse` curves.
- **Mission-control viewer** (0.6): `apogee explore` flies a motor × wind × target grid; the viewer opens on an intro card, a design strip that re-flies the rocket from it, and an "every motor, this wind" reach chart; shareable links; phone layout.

### Changed

- Kestrel's default apogee moved from 4,857 m to 4,938 m (0.5): rounded fin edges by default and two importer fixes.
- `confidence_ellipse` is built on the new `covariance_ellipse`; results are unchanged.

### Known limits

See `docs/roadmap.md` (Backlog): field boundaries in latitude and longitude, airbrake sensor realism, launch-lug drag, supersonic fin lift method, and a 7 mm CG offset on one OpenRocket example.

## 0.1.0 (2026-11-19 to 2026-11-26)

Week 1 and the first upgrade: the 1976 Standard Atmosphere, rocket files and mass model, Barrowman aerodynamics with a drag build-up, a 6-DOF RK4 flight from rail to touchdown, RocketPy validation (apogee within 0.03 %), Monte Carlo dispersion, active airbrakes with a simulated flight computer, and the cinematic 3D viewer on GitHub Pages.
