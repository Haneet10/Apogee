"""Compare Apogee with OpenRocket 23.09 and draw the figure for docs/validation.md.

Reads the reference files written by ``openrocket_reference.py`` (so neither
Java nor OpenRocket is needed), flies the same designs in Apogee and prints the
Markdown tables used in ``docs/validation.md``. Needs matplotlib::

    python validation/openrocket_report.py

Two comparisons for each flight:

* **Each with its own models.** Apogee's drag build-up, mass model and
  aerodynamics against OpenRocket's, from the same ``.ork`` design.
* **Same drag.** Apogee flies OpenRocket's power-off drag table (through a
  ``drag_curve``), which leaves the flight mechanics as the only difference:
  thrust and mass flow, normal force, weathercocking, events and descent.

OpenRocket's own example designs are compared when ``openrocket_reference.py``
has left them in ``validation/.cache/examples`` (they are GPL and are not part
of the repository).
"""

from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass, replace
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from apogee import Aerodynamics, Flight, LaunchSite, Rocket, Wind, simulate
from apogee.dragcurve import DragCurve
from apogee.openrocket import read_ork
from apogee.rotation import rotate

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / "validation" / "openrocket"
EXAMPLES = ROOT / "validation" / ".cache" / "examples"
IMG = ROOT / "docs" / "img"

INK = "#1d2430"
REFERENCE = "#c8553d"
SAME_DRAG = "#3d6fc8"
GRID = "#d9dde3"
MUTED = "#6b7480"


@dataclass(frozen=True)
class Design:
    """One design flown by both programs."""

    title: str
    rocket: Rocket
    ref: dict[str, object]
    stem: str


def load_reference(stem: str) -> dict[str, object]:
    """OpenRocket's numbers for one design."""
    data: dict[str, object] = json.loads((REF / f"{stem}.json").read_text())
    return data


def openrocket_drag(ref: dict[str, object]) -> DragCurve:
    """OpenRocket's power-off Cd table as an Apogee drag curve.

    OpenRocket 23.09 keeps the base drag while the motor burns, so the same
    table serves the whole flight, as it does in OpenRocket.
    """
    rows = ref["aero"]
    assert isinstance(rows, list)
    return DragCurve(
        np.array([r["mach"] for r in rows]),
        np.array([r["cd"] for r in rows]),
        source="OpenRocket 23.09",
    )


def site_for(case: dict[str, float]) -> LaunchSite:
    """A reference case's launch conditions; OpenRocket 23.09's wind is uniform."""
    return LaunchSite(
        rail_length=case["rail_length"],
        tilt=case["tilt"],
        heading=case["heading"],
        wind=Wind(speed=case["wind_speed"], direction=case["wind_from"], exponent=0.0),
    )


def flight_numbers(flight: Flight) -> dict[str, float]:
    """Apogee's flight in the reference file's keys."""
    tr = flight.trajectory
    pos = tr.position
    top = int(np.argmax(pos[:, 2]))
    i2 = int(np.argmin(np.abs(tr.t - 2.0)))
    axis = rotate(tr.attitude[i2], [1.0, 0.0, 0.0])
    return {
        "apogee": flight.apogee,
        "time_to_apogee": flight.time_to_apogee,
        "max_speed": flight.max_speed[0],
        "max_mach": flight.max_mach,
        "rail_exit_speed": flight.rail_exit_speed,
        "landing_time": flight.flight_time,
        "landing_distance": flight.landing_distance,
        "east_at_apogee": float(pos[top, 0]),
        "tilt_at_2s": math.degrees(math.acos(min(1.0, axis[2] / np.linalg.norm(axis)))),
    }


def reference_numbers(stem: str, case: str, ref: dict[str, object]) -> dict[str, float]:
    """OpenRocket's flight in the same keys, with the diagnostics from its CSV."""
    flights = ref["flights"]
    assert isinstance(flights, dict)
    f = flights[case]
    with (REF / f"{stem}-{case}.csv").open() as fh:
        rows = [{k: float(v) if v else math.nan for k, v in r.items()} for r in csv.DictReader(fh)]
    top = min(rows, key=lambda r: abs(r["time"] - f["time_to_apogee"]))
    at2 = min(rows, key=lambda r: abs(r["time"] - 2.0))
    return {
        "apogee": f["apogee"],
        "time_to_apogee": f["time_to_apogee"],
        "max_speed": f["max_speed"],
        "max_mach": f["max_mach"],
        "rail_exit_speed": f["rail_exit_speed"],
        "landing_time": f["landing_time"],
        "landing_distance": math.hypot(f["landing_east"], f["landing_north"]),
        "east_at_apogee": top["east"],
        # OpenRocket's theta is the body axis's elevation above the horizon
        "tilt_at_2s": 90.0 - math.degrees(at2["theta"]),
    }


ROWS = [
    ("Apogee", "apogee", "m", "{:,.1f}", "pct"),
    ("Time to apogee", "time_to_apogee", "s", "{:.2f}", "pct"),
    ("Max speed", "max_speed", "m/s", "{:.1f}", "pct"),
    ("Max Mach", "max_mach", "", "{:.3f}", "pct"),
    ("Rail exit speed", "rail_exit_speed", "m/s", "{:.2f}", "pct"),
    ("Landing", "landing_time", "s", "{:.1f}", "pct"),
    ("Landing distance", "landing_distance", "m", "{:,.0f}", "abs"),
]


def _diff(a: float, b: float, kind: str, unit: str) -> str:
    if kind == "abs":
        return f"{a - b:+,.0f} {unit}".strip()
    return f"{(a - b) / b * 100.0:+.2f} %"


def flight_table(own: dict[str, float], same: dict[str, float], ref: dict[str, float]) -> str:
    """Apogee (own drag), Apogee (OpenRocket's drag) and OpenRocket side by side."""
    lines = [
        "| Quantity | OpenRocket | Apogee, own drag | Apogee, OpenRocket's drag |",
        "|---|--:|--:|--:|",
    ]
    for label, key, unit, fmt, kind in ROWS:
        u = f" {unit}" if unit else ""
        lines.append(
            f"| {label} | {fmt.format(ref[key])}{u} "
            f"| {fmt.format(own[key])}{u} ({_diff(own[key], ref[key], kind, unit)}) "
            f"| {fmt.format(same[key])}{u} ({_diff(same[key], ref[key], kind, unit)}) |"
        )
    return "\n".join(lines)


def static_table(design: Design) -> str:
    """Mass, CG, CP and normal-force slope against OpenRocket's."""
    r, ref = design.rocket, design.ref
    mass = ref["mass"]
    assert isinstance(mass, dict)
    aero = Aerodynamics(r)
    dry, wet = r.dry_mass_properties(), r.mass_properties(0.0)
    rows = [
        ("Dry mass", dry.mass, mass["dry"], "kg", "{:.4f}"),
        ("Dry CG", dry.cg * 1000, mass["dry_cg"] * 1000, "mm", "{:,.1f}"),
        ("Liftoff mass", wet.mass, mass["liftoff"], "kg", "{:.4f}"),
        ("Liftoff CG", wet.cg * 1000, mass["liftoff_cg"] * 1000, "mm", "{:,.1f}"),
    ]
    by_mach = {round(a["mach"], 2): a for a in ref["aero"]}  # type: ignore[union-attr]
    for m in (0.3, 0.9, 1.5):
        a = by_mach[m]
        rows.append(
            (f"CP, Mach {m}", aero.center_of_pressure(m) * 1000, a["cp"] * 1000, "mm", "{:,.1f}")
        )
        rows.append((f"CNα, Mach {m}", aero.cn_alpha(m), a["cn_alpha"], "/rad", "{:.2f}"))
    lines = ["| Quantity | OpenRocket | Apogee | Difference |", "|---|--:|--:|--:|"]
    for label, ours, theirs, unit, fmt in rows:
        if unit == "mm":
            diff = f"{ours - theirs:+.1f} mm"
        else:
            diff = f"{(ours - theirs) / theirs * 100:+.2f} %"
        lines.append(
            f"| {label} | {fmt.format(theirs)} {unit} | {fmt.format(ours)} {unit} | {diff} |"
        )
    return "\n".join(lines)


def drag_table(design: Design) -> str:
    """Zero-lift Cd, power off, at sea level, by Mach number."""
    aero = Aerodynamics(design.rocket)
    by_mach = {round(a["mach"], 2): a for a in design.ref["aero"]}  # type: ignore[union-attr]
    lines = [
        "| Mach | OpenRocket | Apogee | Apogee, motor burning | Difference (off) |",
        "|--:|--:|--:|--:|--:|",
    ]
    for m in (0.1, 0.3, 0.6, 0.9, 1.0, 1.2, 1.5, 2.0):
        theirs = by_mach[m]["cd"]
        off, on = aero.drag(m).total, aero.drag(m, thrusting=True).total
        diff = (off - theirs) / theirs * 100
        lines.append(f"| {m:.1f} | {theirs:.3f} | {off:.3f} | {on:.3f} | {diff:+.1f} % |")
    return "\n".join(lines)


def designs() -> list[Design]:
    """Kestrel, and the OpenRocket examples when they have been extracted."""
    out = [
        Design(
            "Kestrel",
            read_ork(ROOT / "examples" / "kestrel.ork").rocket(),
            load_reference("kestrel"),
            "kestrel",
        )
    ]
    for name in ("A simple model rocket", "Dual parachute deployment"):
        path = EXAMPLES / f"{name}.ork"
        if path.exists() and (REF / f"{name}.json").exists():
            out.append(Design(name, read_ork(path).rocket(), load_reference(name), name))
    return out


def fly_all(
    design: Design,
) -> dict[str, tuple[dict[str, float], dict[str, float], dict[str, float]]]:
    """Every reference case: (Apogee own drag, Apogee OpenRocket's drag, OpenRocket)."""
    same_drag = replace(design.rocket, drag_curve=openrocket_drag(design.ref))
    flights = design.ref["flights"]
    assert isinstance(flights, dict)
    out = {}
    for case, spec in flights.items():
        site = site_for(spec)
        own = flight_numbers(simulate(design.rocket, site))
        same = flight_numbers(simulate(same_drag, site))
        out[case] = (own, same, reference_numbers(design.stem, case, design.ref))
    return out


def style(ax: plt.Axes) -> None:
    """Quiet axes: light grid, no top or right spine."""
    ax.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelsize=9)


def plot(kestrel: Design) -> None:
    """Drag against Mach, and the calm ascent, for Kestrel."""
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
    fig, (left, right) = plt.subplots(1, 2, figsize=(10, 3.8), dpi=160)

    rows = kestrel.ref["aero"]
    assert isinstance(rows, list)
    mach = np.array([r["mach"] for r in rows])
    aero = Aerodynamics(kestrel.rocket)
    left.plot(
        mach, [r["cd"] for r in rows], color=REFERENCE, lw=3.2, alpha=0.45, label="OpenRocket"
    )
    left.plot(mach, [aero.drag(m).total for m in mach], color=INK, lw=1.2, label="Apogee, coasting")
    left.plot(
        mach,
        [aero.drag(m, thrusting=True).total for m in mach],
        color=INK,
        lw=1.0,
        ls=(0, (3, 2)),
        label="Apogee, motor burning",
    )
    left.set_xlabel("Mach number", color=MUTED)
    left.set_ylabel("Zero-lift drag coefficient", color=MUTED)
    left.set_title("Kestrel drag, sea level", loc="left", fontsize=11, color=INK)
    left.set_ylim(0.0, 0.75)
    style(left)
    left.legend(frameon=False, fontsize=9, loc="lower right")

    flights = kestrel.ref["flights"]
    assert isinstance(flights, dict)
    with (REF / "kestrel-calm.csv").open() as fh:
        series = [r for r in csv.DictReader(fh)]
    t = np.array([float(r["time"]) for r in series])
    h = np.array([float(r["altitude"]) for r in series])
    site = site_for(flights["calm"])
    own = simulate(kestrel.rocket, site)
    same = simulate(replace(kestrel.rocket, drag_curve=openrocket_drag(kestrel.ref)), site)
    right.plot(t, h, color=REFERENCE, lw=3.2, alpha=0.45, label="OpenRocket")
    right.plot(
        same.t,
        same.trajectory.position[:, 2],
        color=SAME_DRAG,
        lw=1.2,
        label="Apogee, OpenRocket's drag",
    )
    right.plot(
        own.t,
        own.trajectory.position[:, 2],
        color=INK,
        lw=1.0,
        ls=(0, (3, 2)),
        label="Apogee, own drag",
    )
    right.set_xlim(0, 40)
    right.set_ylim(0, 5400)
    right.set_xlabel("Time after ignition [s]", color=MUTED)
    right.set_ylabel("Altitude [m]", color=MUTED)
    right.set_title("Calm air: ascent to apogee", loc="left", fontsize=11, color=INK)
    style(right)
    right.legend(frameon=False, fontsize=9, loc="lower right")

    fig.tight_layout()
    fig.savefig(IMG / "validation-openrocket.png", facecolor="white")
    plt.close(fig)


def main() -> None:
    """Print every table and draw the figure."""
    all_designs = designs()
    for d in all_designs:
        print(f"\n## {d.title}\n")
        print(static_table(d))
        print()
        print(drag_table(d))
        for case, (own, same, ref) in fly_all(d).items():
            print(f"\n### {case}\n")
            print(flight_table(own, same, ref))
            print(
                f"\nDrift at apogee: OpenRocket {ref['east_at_apogee']:+.0f} m, Apogee "
                f"{own['east_at_apogee']:+.0f} m (own drag), {same['east_at_apogee']:+.0f} m "
                f"(OpenRocket's drag). Body tilt at 2 s: {ref['tilt_at_2s']:.2f}°, "
                f"{own['tilt_at_2s']:.2f}°, {same['tilt_at_2s']:.2f}°."
            )
    plot(all_designs[0])
    print(f"\nwrote {IMG / 'validation-openrocket.png'}")


if __name__ == "__main__":
    main()
