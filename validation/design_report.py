"""Validate the design tools: motor finder, stability and dispersion.

Prints the Markdown tables in ``docs/validation.md`` ("The design tools") and
writes ``validation/design/montecarlo.json``, the Monte Carlo reference the
test suite checks the error budget against. Reads OpenRocket's numbers from
``validation/openrocket/kestrel.json`` (written by ``openrocket_reference.py``),
so neither Java nor OpenRocket is needed::

    python validation/design_report.py            # about 4 minutes on 4 cores
    python validation/design_report.py --runs 200 # quicker, rougher

Three checks:

* **Motor finder against OpenRocket.** Kestrel on each of the twelve catalogue
  motors that ``apogee pick --adapters`` flies, in calm air, flown by
  OpenRocket 23.09 with its own thrust curves. Apogee flies them twice: as
  ``apogee pick`` does (catalogue curve, own drag), and on OpenRocket's curve
  and drag table, which leaves only the flight mechanics to differ.
* **Stability through the flight against OpenRocket.** OpenRocket's stability
  column (CP − CG in calibres at every step) against ``apogee stability`` over
  the same flights, from rail exit to apogee.
* **Error budget against Monte Carlo.** ``apogee dispersion --budget``
  propagates each input's 1σ linearly (17 flights). A 1,000-flight Monte Carlo
  run measures the same spreads directly, and a least-squares fit of its
  results on its own inputs gives each input's share independently.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
from matplotlib.axes import Axes

from apogee import Aerodynamics, LaunchSite, Wind, load_rocket, simulate
from apogee.budget import INPUTS, error_budget
from apogee.cli import example_path
from apogee.dragcurve import DragCurve
from apogee.montecarlo import Dispersion, Scatter, monte_carlo
from apogee.motor import Motor
from apogee.motors import MotorCatalog
from apogee.stability import stability_history

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / "validation" / "openrocket"
OUT = ROOT / "validation" / "design"

# The documented dispersion case: Kestrel, 4 m/s west wind, 5 m vertical rail.
MC_SITE = LaunchSite(wind=Wind(speed=4.0, direction=270.0))
MC_DT, MC_DESCENT_DT, MC_SEED = 0.05, 0.5, 2026


def openrocket() -> dict[str, object]:
    """OpenRocket's Kestrel reference, including the motor swaps."""
    data: dict[str, object] = json.loads((REF / "kestrel.json").read_text())
    return data


def openrocket_drag(ref: dict[str, object]) -> DragCurve:
    """OpenRocket's power-off Cd table (it keeps base drag while the motor burns)."""
    rows = ref["aero"]
    assert isinstance(rows, list)
    return DragCurve(
        np.array([r["mach"] for r in rows]),
        np.array([r["cd"] for r in rows]),
        source="OpenRocket 23.09",
    )


def openrocket_motor(m: dict[str, object]) -> Motor:
    """OpenRocket's thrust curve and masses as an Apogee motor."""
    launch, burnout = float(m["launch_mass"]), float(m["burnout_mass"])  # type: ignore[arg-type]
    return Motor(
        designation=str(m["common_name"]),
        manufacturer=str(m["manufacturer"]),
        diameter=float(m["diameter"]),  # type: ignore[arg-type]
        length=float(m["length"]),  # type: ignore[arg-type]
        delays=(),
        propellant_mass=launch - burnout,
        loaded_mass=launch,
        time=np.array(m["time"], dtype=np.float64),
        thrust=np.array(m["thrust"], dtype=np.float64),
    )


def stability_trace(name: str) -> tuple[np.ndarray, np.ndarray]:
    """OpenRocket's (time, stability [cal]) for one motor swap."""
    stem = "kestrel-motor-" + "-".join(name.split())
    with (REF / f"{stem}.csv").open() as fh:
        rows = list(csv.DictReader(fh))

    def col(key: str) -> np.ndarray:
        return np.array([float(r[key]) if r[key] else math.nan for r in rows])

    return col("time"), col("stability")


def motor_rows(ref: dict[str, object]) -> list[dict[str, float | str]]:
    """Every motor swap, flown three ways."""
    kestrel = load_rocket(example_path("rocket.yaml"))
    same_drag = replace(kestrel, drag_curve=openrocket_drag(ref))
    catalog = MotorCatalog.load(use_env=False)
    swaps = ref["motor_flights"]
    assert isinstance(swaps, dict)
    site = LaunchSite()
    rows: list[dict[str, float | str]] = []
    for name, f in swaps.items():
        (entry,) = catalog.search(name)
        own_rocket = kestrel.with_motor(entry.motor)
        own = simulate(own_rocket, site, airbrakes=False)
        same = simulate(same_drag.with_motor(openrocket_motor(f["motor"])), site, airbrakes=False)
        # Apogee's own drag build-up, but with the full base drag kept while the motor
        # burns, as OpenRocket 23.09 does: isolates that one modelling choice.
        aero = Aerodynamics(own_rocket)
        mach = np.linspace(0.01, 2.5, 250)
        kept = replace(
            own_rocket,
            drag_curve=DragCurve(mach, np.array([aero.drag(m).total for m in mach])),
        )
        base_kept = simulate(kept, site, airbrakes=False)
        stab = stability_history(own)
        t_or, s_or = stability_trace(name)
        window = stab.in_window & (stab.t >= stab.rail_exit_time + 0.1)
        ok = np.isfinite(s_or)
        ours = stab.margin[window]
        theirs = np.interp(stab.t[window], t_or[ok], s_or[ok])
        # OpenRocket's minimum over the same window (rail exit to 15 m/s near apogee)
        or_window = ok & (t_or >= stab.rail_exit_time + 0.1) & (t_or <= stab.t[window][-1])
        rows.append(
            {
                "name": name,
                "impulse": entry.motor.total_impulse,
                "or_impulse": float(f["motor"]["total_impulse"]),
                "apogee": own.apogee,
                "same": same.apogee,
                "base_kept": base_kept.apogee,
                "or_apogee": float(f["apogee"]),
                "rail_exit": own.rail_exit_speed,
                "or_rail_exit": float(f["rail_exit_speed"]),
                "margin_rail": stab.rail_exit_margin,
                "or_margin_rail": float(np.interp(stab.rail_exit_time + 0.1, t_or[ok], s_or[ok])),
                "margin_burnout": stab.burnout_margin,
                "or_margin_burnout": float(np.interp(stab.burnout_time, t_or[ok], s_or[ok])),
                "margin_min": float(ours.min()),
                "or_margin_min": float(s_or[or_window].min()),
                "margin_dev": float(np.max(np.abs(ours - theirs))),
                "burn_time": float(f["motor"]["burn_time"]),
            }
        )
    return rows


def rank(values: list[float]) -> list[int]:
    """1 for the highest value."""
    order = sorted(range(len(values)), key=lambda i: -values[i])
    out = [0] * len(values)
    for r, i in enumerate(order, start=1):
        out[i] = r
    return out


def motor_table(rows: list[dict[str, float | str]]) -> str:
    """Apogee per motor: OpenRocket, Apogee with OpenRocket's curve and drag, apogee pick."""
    rows = sorted(rows, key=lambda r: -float(r["or_apogee"]))
    r_or = rank([float(r["or_apogee"]) for r in rows])
    r_own = rank([float(r["apogee"]) for r in rows])
    out = [
        "| Motor | Impulse [N·s] Apogee / OR | Burn [s] | OpenRocket [m] "
        "| Same curve and drag | `apogee pick` | Base drag kept | Rank OR / pick |",
        "|---|--:|--:|--:|--:|--:|--:|:-:|",
    ]
    for r, a, b in zip(rows, r_or, r_own, strict=True):
        ref = float(r["or_apogee"])

        def vs(key: str, digits: int, r: dict[str, float | str] = r, ref: float = ref) -> str:
            value = float(r[key])
            return f"{value:,.0f} m ({100 * (value / ref - 1):+.{digits}f} %)"

        out.append(
            f"| {r['name']} | {float(r['impulse']):,.0f} / {float(r['or_impulse']):,.0f} | "
            f"{float(r['burn_time']):.1f} | {ref:,.0f} | {vs('same', 2)} | {vs('apogee', 1)} | "
            f"{vs('base_kept', 1)} | {a} / {b} |"
        )
    return "\n".join(out)


def stability_table(rows: list[dict[str, float | str]]) -> str:
    """Static margin at rail exit, burnout and its minimum, both programs."""
    out = [
        "| Motor | Rail exit [cal] | Burnout [cal] | Minimum [cal] | Largest gap [cal] |",
        "|---|--:|--:|--:|--:|",
    ]
    for r in sorted(rows, key=lambda r: -float(r["or_apogee"])):
        out.append(
            f"| {r['name']} | {float(r['margin_rail']):.2f} / {float(r['or_margin_rail']):.2f} | "
            f"{float(r['margin_burnout']):.2f} / {float(r['or_margin_burnout']):.2f} | "
            f"{float(r['margin_min']):.2f} / {float(r['or_margin_min']):.2f} | "
            f"{float(r['margin_dev']):.2f} |"
        )
    return "\n".join(out)


def standardised_inputs(d: Dispersion, scatter: Scatter) -> np.ndarray:
    """Each Monte Carlo draw's inputs in standard deviations from nominal.

    The tilt is signed in the plane of the nominal heading (a rail leaning
    back is a negative tilt), matching how :mod:`apogee.budget` varies it.
    """
    n = d.nominal
    cols = []
    for name, _ in INPUTS:
        x = np.array([getattr(s, name) for s in d.samples], dtype=np.float64)
        if name == "tilt":
            heading = np.radians([s.heading - n.heading for s in d.samples])
            x = x * np.sign(np.cos(heading))
        if name in ("wind_direction", "heading"):
            x = (x - getattr(n, name) + 180.0) % 360.0 - 180.0 + getattr(n, name)
        sigma = getattr(scatter, name)
        cols.append((x - getattr(n, name)) / sigma if sigma > 0 else np.zeros_like(x))
    return np.column_stack(cols)


def regression(z: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Least-squares slopes of ``y`` on the standardised inputs: each one's 1σ effect."""
    a = np.column_stack([np.ones(len(y)), z])
    coef, *_ = np.linalg.lstsq(a, y, rcond=None)
    return coef[1:]


def sigma_interval(sigma: float, n: int) -> tuple[float, float]:
    """Approximate 95 % interval of a sample standard deviation from ``n`` draws."""
    half = 1.96 / math.sqrt(2.0 * (n - 1))
    return sigma * (1.0 - half), sigma * (1.0 + half)


def dispersion_section(runs: int) -> tuple[str, dict[str, object]]:
    """Error budget against a Monte Carlo run of the documented Kestrel case."""
    kestrel = load_rocket(example_path("rocket.yaml"))
    scatter = Scatter()
    started = time.monotonic()
    budget = error_budget(kestrel, MC_SITE, dt=MC_DT, descent_dt=MC_DESCENT_DT)
    t_budget = time.monotonic() - started
    started = time.monotonic()
    d = monte_carlo(kestrel, MC_SITE, runs=runs, seed=MC_SEED, dt=MC_DT, descent_dt=MC_DESCENT_DT)
    t_mc = time.monotonic() - started
    ok = d.landed
    z = standardised_inputs(d, scatter)[ok]
    fit_apogee = regression(z, d.apogee[ok])
    fit_east = regression(z, d.east[ok])
    fit_north = regression(z, d.north[ok])
    fit_dist = regression(z, d.landing_distance[ok])

    apogee_sigma = float(d.apogee[ok].std(ddof=1))
    dist_sigma = float(d.landing_distance[ok].std(ddof=1))
    e_mc, e_lin = d.ellipse(0.95), budget.ellipse(0.95)
    n = int(ok.sum())
    lo, hi = sigma_interval(apogee_sigma, n)
    dlo, dhi = sigma_interval(dist_sigma, n)
    lines = [
        f"Kestrel, 4 m/s west wind, default scatter. Budget: {len(INPUTS) * 2 + 1} flights, "
        f"{t_budget:.0f} s. Monte Carlo: {n:,} flights (seed {MC_SEED}), {t_mc:.0f} s.",
        "",
        "| | Error budget | Monte Carlo | Monte Carlo 95 % interval |",
        "|---|--:|--:|--:|",
        f"| Apogee 1σ [m] | {budget.apogee_sigma:.0f} | {apogee_sigma:.0f} "
        f"| {lo:.0f} to {hi:.0f} |",
        f"| Landing distance 1σ [m] | {budget.landing_distance_sigma:.0f} | {dist_sigma:.0f} "
        f"| {dlo:.0f} to {dhi:.0f} |",
        f"| 95 % ellipse, long axis [m] | {2 * e_lin.semi_major:,.0f} | "
        f"{2 * e_mc.semi_major:,.0f} | |",
        f"| 95 % ellipse, short axis [m] | {2 * e_lin.semi_minor:,.0f} | "
        f"{2 * e_mc.semi_minor:,.0f} | |",
        f"| 95 % ellipse, centre [m E] | {e_lin.east:,.0f} | {e_mc.east:,.0f} | |",
        f"| Mean apogee vs nominal [m] | {budget.nominal.apogee:,.0f} | "
        f"{float(d.apogee[ok].mean()):,.0f} | |",
        "",
        "Each input's 1σ effect: the budget's ±1σ difference against the least-squares "
        "slope fitted to the Monte Carlo flights.",
        "",
        "| Input | ±1σ | Apogee, budget [m] | Apogee, fitted [m] | Landing east, budget [m] "
        "| fitted [m] | Landing north, budget [m] | fitted [m] |",
        "|---|--:|--:|--:|--:|--:|--:|--:|",
    ]
    contributions = {c.name: c for c in budget.contributions}
    per_input = {}
    for i, (name, label) in enumerate(INPUTS):
        c = contributions[name]
        lines.append(
            f"| {label} | {c.sigma_text} | {c.apogee:+.0f} | {fit_apogee[i]:+.0f} | "
            f"{c.east:+.0f} | {fit_east[i]:+.0f} | {c.north:+.0f} | {fit_north[i]:+.0f} |"
        )
        per_input[name] = {
            "apogee": float(fit_apogee[i]),
            "east": float(fit_east[i]),
            "north": float(fit_north[i]),
            "landing_distance": float(fit_dist[i]),
        }
    held = float(np.mean(e_lin.contains(d.east[ok], d.north[ok])))
    lines += [
        "",
        f"The budget's 95 % ellipse holds {100 * held:.1f} % of the Monte Carlo landings.",
    ]
    reference: dict[str, object] = {
        "case": "Kestrel (examples/rocket.yaml), 5 m vertical rail, 4 m/s wind from 270°",
        "scatter": "default",
        "runs": n,
        "seed": MC_SEED,
        "dt": MC_DT,
        "descent_dt": MC_DESCENT_DT,
        "apogee_mean": float(d.apogee[ok].mean()),
        "apogee_sigma": apogee_sigma,
        "landing_distance_sigma": dist_sigma,
        "ellipse_95": {
            "east": e_mc.east,
            "north": e_mc.north,
            "semi_major": e_mc.semi_major,
            "semi_minor": e_mc.semi_minor,
            "bearing": e_mc.bearing,
        },
        "fitted": per_input,
        "budget_ellipse_holds": held,
    }
    return "\n".join(lines), reference


INK = "#1d2430"
REFERENCE = "#c8553d"
SAME = "#3d6fc8"
GRID = "#d9dde3"
MUTED = "#6b7480"


def style(ax: Axes) -> None:
    """Quiet axes, as in the other validation figures."""
    ax.grid(True, axis="x", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelsize=9)


def plot(rows: list[dict[str, float | str]], reference: dict[str, object]) -> Path:
    """Motor apogees against OpenRocket, and the error budget against the Monte Carlo fit."""
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
    fig, (left, mid, right) = plt.subplots(
        1, 3, figsize=(12, 4.2), dpi=160, gridspec_kw={"width_ratios": [1.35, 1, 1]}
    )
    rows = sorted(rows, key=lambda r: float(r["or_apogee"]))
    y = np.arange(len(rows))
    left.scatter(
        [float(r["or_apogee"]) / 1000 for r in rows], y, s=120, color=REFERENCE, alpha=0.35,
        label="OpenRocket", zorder=2,
    )  # fmt: skip
    left.scatter(
        [float(r["same"]) / 1000 for r in rows], y, s=14, color=SAME,
        label="Apogee, same curve and drag", zorder=3,
    )  # fmt: skip
    left.scatter(
        [float(r["apogee"]) / 1000 for r in rows], y, s=26, facecolors="none", edgecolors=INK,
        linewidths=1.0, label="apogee pick (own curve and drag)", zorder=3,
    )  # fmt: skip
    left.set_yticks(y, [str(r["name"]).replace("Animal Motor Works", "AMW") for r in rows])
    left.set_xlabel("Apogee [km], Kestrel, calm", color=MUTED)
    left.set_title("Motor finder against OpenRocket", loc="left", fontsize=11, color=INK)
    style(left)
    left.legend(frameon=False, fontsize=8, loc="lower right")

    kestrel = load_rocket(example_path("rocket.yaml"))
    budget = error_budget(kestrel, MC_SITE, dt=MC_DT, descent_dt=MC_DESCENT_DT)
    fitted = reference["fitted"]
    assert isinstance(fitted, dict)
    labels = [label for _, label in INPUTS]
    by = {c.name: c for c in budget.contributions}
    yi = np.arange(len(INPUTS))[::-1]
    for ax, title, ours, theirs in (
        (
            mid,
            "1σ effect on apogee [m]",
            [by[n].apogee for n, _ in INPUTS],
            [fitted[n]["apogee"] for n, _ in INPUTS],
        ),
        (
            right,
            "1σ shift of the landing point [m]",
            [by[n].landing_shift for n, _ in INPUTS],
            [math.hypot(fitted[n]["east"], fitted[n]["north"]) for n, _ in INPUTS],
        ),
    ):
        ax.barh(yi, ours, height=0.55, color=SAME, alpha=0.85, label="Error budget, 17 flights")
        ax.scatter(
            theirs, yi, marker="|", s=160, color=REFERENCE, linewidths=2.0, zorder=3,
            label=f"Fitted to {reference['runs']:,} Monte Carlo flights",
        )  # fmt: skip
        ax.axvline(0.0, color=MUTED, linewidth=0.8)
        ax.set_yticks(yi, labels if ax is mid else [""] * len(labels))
        ax.set_title(title, loc="left", fontsize=11, color=INK)
        style(ax)
    right.legend(frameon=False, fontsize=8, loc="center right")
    fig.tight_layout()
    path = ROOT / "docs" / "img" / "validation-design.png"
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


def main() -> None:
    """Print every table and write the Monte Carlo reference."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=1000, help="Monte Carlo flights")
    parser.add_argument(
        "--plot-only",
        action="store_true",
        help="redraw the figure from the committed Monte Carlo reference",
    )
    args = parser.parse_args()
    ref = openrocket()
    rows = motor_rows(ref)
    if args.plot_only:
        print(f"wrote {plot(rows, json.loads((OUT / 'montecarlo.json').read_text()))}")
        return
    print("## Motor finder against OpenRocket\n")
    print(motor_table(rows))
    print("\n## Stability against OpenRocket (Apogee / OpenRocket)\n")
    print(stability_table(rows))
    text, reference = dispersion_section(args.runs)
    print("\n## Error budget against Monte Carlo\n")
    print(text)
    OUT.mkdir(exist_ok=True)
    (OUT / "montecarlo.json").write_text(json.dumps(reference, indent=2) + "\n")
    print(f"\nwrote {OUT / 'montecarlo.json'}")
    print(f"wrote {plot(rows, reference)}")


if __name__ == "__main__":
    main()
