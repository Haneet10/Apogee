"""Design commands: ``apogee motors``, ``apogee pick`` and ``apogee stability``.

``apogee motors [QUERY]``
    List the motor catalogue (bundled certified curves plus your own folders),
    filtered by words, impulse class, diameter, maker or "fits this rocket".
``apogee pick [ROCKET]``
    Fly every catalogue motor that fits the rocket's mount and rank them by
    apogee (or closeness to ``--target``), with pre-flight safety checks.
``apogee stability [ROCKET]``
    The static margin through the flight: CG and CP at each event, the
    minimum and when it happens, max dynamic pressure, and a margin trace.
``apogee explore [ROCKET]``
    Fly a grid of motors, winds and airbrake targets and write a playback
    file for each plus a ``designs.json`` manifest, for the viewer's design
    panel.
``apogee import DESIGN.ork``
    Translate an OpenRocket design into a rocket YAML file, listing what was
    approximated or left out, with its mass, CG, CP and margin.

These live apart from :mod:`apogee.cli` to keep each file readable; the
parsers are added by :func:`add_parsers`.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from pathlib import Path
from typing import TextIO

import numpy as np

from apogee import cli
from apogee.aero import Aerodynamics
from apogee.environment import LaunchSite
from apogee.explore import explore
from apogee.flight import FlightError, simulate
from apogee.motors import CatalogEntry, MotorCatalog, MotorNotFoundError, resolve_motor
from apogee.openrocket import read_ork
from apogee.pick import MIN_RAIL_EXIT_SPEED, PickResult, pick_motors
from apogee.rocket import Rocket, RocketFileError, load_rocket
from apogee.stability import MARGINAL, OVERSTABLE, StabilityHistory, stability_history

__all__ = ["add_parsers", "margin_trace"]


def _cmd_import(args: argparse.Namespace, out: TextIO) -> int:
    source = Path(args.file)
    try:
        imported = read_ork(source)
        rocket = imported.rocket()
    except (FileNotFoundError, RocketFileError) as exc:
        return cli._error(exc)
    target = Path(args.output) if args.output else Path(source.stem.replace(" ", "_") + ".yaml")
    if target.resolve() == source.resolve():
        return cli._error("the output would overwrite the .ork file; give -o another name")

    motor = rocket.motor
    motor_text = f"{motor.manufacturer} {motor.designation}" if motor else "no motor"
    out.write(f"{rocket.name}  ·  from {source.name} ({imported.creator})\n")
    out.write(
        f"{len(rocket.parts)} parts  ·  {rocket.length * 1000:,.0f} mm long  ·  "
        f"{rocket.diameter * 1000:.0f} mm across  ·  {motor_text}\n\n"
    )
    dry = rocket.dry_mass_properties()
    rows = [["Dry mass", f"{dry.mass:,.3f}", "kg"], ["Dry CG", f"{dry.cg * 1000:,.0f}", "mm"]]
    if motor is not None:
        wet = rocket.mass_properties(0.0)
        cp = Aerodynamics(rocket).center_of_pressure(0.3)
        margin = (cp - wet.cg) / rocket.diameter
        rows += [
            ["Liftoff mass", f"{wet.mass:,.3f}", "kg"],
            ["Liftoff CG", f"{wet.cg * 1000:,.0f}", "mm"],
            ["CP at Mach 0.3", f"{cp * 1000:,.0f}", "mm"],
            ["Static margin", f"{margin:.2f}", "cal"],
        ]
    cli._table([("Imported", ""), ("Value", ""), ("Unit", "")], rows, out, left=1)
    out.write("\nCompare these with OpenRocket's own CG, CP and mass for the same design.\n")
    if imported.notes:
        out.write("\nApproximated or left out:\n")
        for n in imported.notes:
            out.write(f"  - {n}\n")
    if args.output == "-":
        out.write("\n" + imported.yaml(Path.cwd()))
        return 0
    try:
        target.write_text(imported.yaml(target.resolve().parent), encoding="utf-8")
    except OSError as exc:
        return cli._error(f"cannot write {target}: {exc.strerror or exc}")
    out.write(f"\nWrote {target}. Fly it with:  apogee simulate {target}\n")
    if motor is None:
        out.write("Add a `motor:` section first (see `apogee motors`).\n")
    return 0


_MARK = {"ok": " ", "warn": "!", "fail": "✗"}


def _catalog(args: argparse.Namespace) -> MotorCatalog:
    return MotorCatalog.load(args.motor_dir or ())


def _site(args: argparse.Namespace) -> LaunchSite:
    return cli.site_from_args(args)


def _diameter(text: str) -> float:
    """``75`` (mm), ``75mm`` or ``2.95in`` to metres."""
    t = text.strip().lower()
    try:
        if t.endswith("mm"):
            return float(t[:-2]) / 1000.0
        if t.endswith("in"):
            return float(t[:-2]) * 0.0254
        return float(t) / 1000.0
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"expected a diameter such as 54 or 54mm or 2.1in, got {text!r}"
        ) from None


# --- apogee motors -------------------------------------------------------------


def _motor_row(e: CatalogEntry, fit_note: str | None = None) -> list[str]:
    m = e.motor
    row = [
        e.maker,
        e.short_name,
        f"{m.diameter * 1000:.0f}",
        f"{m.length * 1000:.0f}",
        f"{m.total_impulse:,.0f}",
        m.impulse_class,
        f"{m.average_thrust:,.0f}",
        f"{m.burn_time:.2f}",
        f"{m.specific_impulse:.0f}",
    ]
    if fit_note is not None:
        row.append(fit_note)
    return row


def _cmd_motors(args: argparse.Namespace, out: TextIO) -> int:
    try:
        catalog = _catalog(args)
        rocket = load_rocket(args.fits) if args.fits else None
    except (FileNotFoundError, NotADirectoryError, RocketFileError) as exc:
        return cli._error(exc)
    found = catalog.search(
        " ".join(args.query),
        impulse_class=args.impulse_class,
        diameter=args.diameter,
        maker=args.maker,
    )
    notes: dict[str, str] = {}
    if rocket is not None:
        kept = []
        for e in found:
            fit = rocket.motor_fit(e.motor)
            if fit.fits:
                kept.append(e)
                notes[e.name] = "adapter" if fit.adapter else "fits"
        found = kept
    if args.csv:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(
            [
                "maker",
                "motor",
                "designation",
                "diameter_mm",
                "length_mm",
                "impulse_Ns",
                "class",
                "average_thrust_N",
                "burn_time_s",
                "isp_s",
                "propellant_kg",
                "loaded_kg",
                "file",
            ]
        )
        for e in found:
            m = e.motor
            writer.writerow(
                [
                    e.maker,
                    e.short_name,
                    m.designation,
                    f"{m.diameter * 1000:.1f}",
                    f"{m.length * 1000:.0f}",
                    f"{m.total_impulse:.1f}",
                    m.impulse_class,
                    f"{m.average_thrust:.1f}",
                    f"{m.burn_time:.3f}",
                    f"{m.specific_impulse:.1f}",
                    f"{m.propellant_mass:.4f}",
                    f"{m.loaded_mass:.4f}",
                    str(e.path),
                ]
            )
        return 0
    if not found:
        out.write(
            f"No motors match among the {len(catalog)} in the catalogue. "
            "Try fewer filters, or `apogee motors` to list them all.\n"
        )
        return 1
    columns = [
        ("Maker", ""),
        ("Motor", ""),
        ("Ø", "mm"),
        ("Length", "mm"),
        ("Impulse", "N·s"),
        ("Class", ""),
        ("Avg thrust", "N"),
        ("Burn", "s"),
        ("Isp", "s"),
    ]
    if rocket is not None:
        columns.append(("Mount", ""))
    rows = [_motor_row(e, notes.get(e.name) if rocket else None) for e in found]
    cli._table(columns, rows, out, left=2)
    where = f" that fit {rocket.name}" if rocket else ""
    out.write(f"\n{len(found)} of {len(catalog)} motors{where}.")
    out.write(" Details: apogee motor NAME   ·   fly them all: apogee pick ROCKET\n")
    for w in catalog.warnings:
        out.write(f"warning: {w}\n")
    return 0


# --- apogee pick ---------------------------------------------------------------


def _pick_rows(result: PickResult) -> list[list[str]]:
    best = result.best
    rows = []
    for c in result.candidates:
        rows.append(
            [
                "→" if c is best else _MARK[c.status],
                c.name,
                f"{c.entry.motor.diameter * 1000:.0f}" + ("*" if c.fit.adapter else ""),
                f"{c.entry.motor.total_impulse:,.0f}",
                f"{c.apogee:,.0f}",
                f"{c.apogee - result.target:+,.0f}" if result.target is not None else "",
                f"{c.max_mach:.2f}",
                f"{c.max_g:.1f}",
                f"{c.rail_exit_speed:.1f}",
                f"{c.thrust_to_weight:.1f}",
                f"{c.min_margin:.2f}",
                "—" if math.isnan(c.landing_distance) else f"{c.landing_distance:,.0f}",
            ]
        )
    return rows


def _write_pick_csv(result: PickResult, path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(
            [
                "rank",
                "motor",
                "designation",
                "diameter_mm",
                "adapter",
                "impulse_Ns",
                "apogee_m",
                "time_to_apogee_s",
                "max_mach",
                "max_g",
                "rail_exit_mps",
                "thrust_to_weight",
                "liftoff_mass_kg",
                "rail_margin_cal",
                "min_margin_cal",
                "min_margin_time_s",
                "landing_distance_m",
                "status",
                "notes",
            ]
        )
        for i, c in enumerate(result.candidates, start=1):
            m = c.entry.motor
            w.writerow(
                [
                    i,
                    c.name,
                    m.designation,
                    f"{m.diameter * 1000:.0f}",
                    int(c.fit.adapter),
                    f"{m.total_impulse:.1f}",
                    f"{c.apogee:.2f}",
                    f"{c.time_to_apogee:.2f}",
                    f"{c.max_mach:.3f}",
                    f"{c.max_g:.2f}",
                    f"{c.rail_exit_speed:.2f}",
                    f"{c.thrust_to_weight:.2f}",
                    f"{c.liftoff_mass:.3f}",
                    f"{c.rail_margin:.3f}",
                    f"{c.min_margin:.3f}",
                    f"{c.min_margin_time:.2f}",
                    f"{c.landing_distance:.1f}",
                    c.status,
                    "; ".join(p.detail for p in c.problems),
                ]
            )


def _mount_line(rocket: Rocket) -> str:
    mount = rocket.motor_mount
    if mount is None:
        return "no motor mount (any motor sits flush with the tail)"
    inner = getattr(mount.component, "inner_diameter", 0.0)
    room = mount.component.length + rocket.motor_overhang
    return (
        f"mount {inner * 1000:.1f} mm inside, motors up to {room * 1000:.0f} mm long "
        f"({rocket.motor_overhang * 1000:.0f} mm overhang)"
    )


def _cmd_pick(args: argparse.Namespace, out: TextIO) -> int:
    try:
        rocket = load_rocket(args.file or cli.example_path("rocket.yaml"))
        catalog = _catalog(args)
        site = _site(args)
    except (FileNotFoundError, NotADirectoryError, RocketFileError, ValueError) as exc:
        return cli._error(exc)
    motors = catalog.search(
        " ".join(args.query or []), impulse_class=args.impulse_class, maker=args.maker
    )
    if not motors:
        return cli._error("no catalogue motors match those filters; see `apogee motors`")

    out.write(f"{rocket.name}  ·  {_mount_line(rocket)}\n")
    out.write(cli._site_description(site) + "\n")
    interactive = sys.stderr.isatty() and out is sys.stdout

    def progress(done: int, total: int) -> None:
        if interactive:
            print(f"\rflying {done}/{total} motors", end="", file=sys.stderr, flush=True)

    result = pick_motors(
        rocket,
        motors,
        site,
        target=args.target,
        ceiling=args.ceiling,
        adapters=args.adapters,
        dt=args.dt,
        workers=args.workers,
        progress=progress,
    )
    if interactive:
        print("\r" + " " * 30 + "\r", end="", file=sys.stderr, flush=True)
    fitted = len(result.candidates)
    out.write(
        f"{fitted} of {len(motors)} motors fit and flew"
        + (f"; ranked by distance from a {args.target:,.0f} m target" if args.target else "")
        + "\n\n"
    )
    if not result.candidates:
        out.write("No motor in the catalogue fits this mount.\n")
    else:
        columns = [
            ("", ""),
            ("Motor", ""),
            ("Ø", "mm"),
            ("Impulse", "N·s"),
            ("Apogee", "m"),
            ("vs target", "m"),
            ("Mach", ""),
            ("Max", "g"),
            ("Off rail", "m/s"),
            ("T/W", ""),
            ("Margin", "cal"),
            ("Drift", "m"),
        ]
        rows = _pick_rows(result)
        if result.target is None:
            columns.pop(5)
            rows = [r[:5] + r[6:] for r in rows]
        cli._table(columns, rows, out, left=2)
        legend = "Margin is the lowest static margin in flight. Drift is pad to touchdown."
        if any(c.fit.adapter for c in result.candidates):
            legend += " * in an adapter."
        out.write(legend + "\n")
        best = result.best
        out.write("\n")
        if best is not None:
            how = (
                f"{best.apogee - result.target:+,.0f} m from the target"
                if result.target is not None
                else "the highest that passes every check"
            )
            out.write(f"→ {best.name}: {best.apogee:,.0f} m, {how}.\n")
        else:
            out.write("No motor passes every check; see the notes below.\n")
        flagged = [c for c in result.candidates if c.problems and c.status != "ok"]
        if flagged:
            out.write("\n")
            for c in flagged:
                for p in c.problems:
                    if p.level != "ok":
                        out.write(f"{_MARK[p.level]} {c.name}: {p.detail}\n")
    if result.rejected and not args.quiet:
        out.write("\nNot flown:\n")
        for r in result.rejected:
            out.write(f"  {r.entry.name}: {r.reason}\n")
    out.write(
        f"\nChecks: liftoff thrust-to-weight ≥ 3 (NAR HPR Safety Code), off the rail at "
        f"≥ {MIN_RAIL_EXIT_SPEED:.1f} m/s, margin ≥ {MARGINAL:.0f} cal through the flight.\n"
    )
    if args.csv:
        try:
            _write_pick_csv(result, Path(args.csv))
        except OSError as exc:
            return cli._error(f"cannot write {args.csv}: {exc.strerror or exc}")
        out.write(f"Wrote {len(result.candidates)} flights to {args.csv}\n")
    return 0


# --- apogee explore -------------------------------------------------------------


def _cmd_explore(args: argparse.Namespace, out: TextIO) -> int:
    try:
        rocket = load_rocket(args.file or cli.example_path("kestrel-airbrakes.yaml"))
        catalog = _catalog(args)
        site = LaunchSite(
            rail_length=args.rail, tilt=args.tilt, heading=args.heading, altitude=args.elevation
        )
        if args.motors:
            motors = [catalog.get(name) for name in args.motors]
        else:
            motors = [
                e
                for e in catalog.search("")
                if (fit := rocket.motor_fit(e.motor)).fits and not fit.adapter
            ]
        if not motors:
            return cli._error(f"no catalogue motor fits {rocket.name}; see `apogee motors --fits`")
        interactive = sys.stderr.isatty() and out is sys.stdout

        def progress(done: int, total: int) -> None:
            if interactive:
                print(f"\rflown {done}/{total}", end="", file=sys.stderr, flush=True)

        space = explore(
            rocket,
            motors,
            args.winds,
            args.targets or [],
            site=site,
            wind_from=args.wind_from,
            dt=args.dt,
            workers=args.workers,
            progress=progress,
        )
        if interactive:
            print("\r" + " " * 20 + "\r", end="", file=sys.stderr, flush=True)
        path = space.write(args.out)
    except (
        FileNotFoundError,
        NotADirectoryError,
        RocketFileError,
        MotorNotFoundError,
        FlightError,
        ValueError,
    ) as exc:
        return cli._error(exc)
    except OSError as exc:
        return cli._error(f"cannot write to {args.out}: {exc.strerror or exc}")

    m = space.manifest
    out.write(
        f"{rocket.name}  ·  {len(m['motors'])} motors × {len(m['winds'])} winds × "
        f"{len(m['targets'])} settings = {len(m['runs'])} flights\n"
    )
    out.write(
        cli._site_description(site).split("  ·  ")[0] + f"  ·  wind from "
        f"{cli.compass(args.wind_from)} ({args.wind_from:g}°)\n\n"
    )
    names = {mo["key"]: mo["name"] for mo in m["motors"]}
    columns = [("Motor", ""), ("Wind", "m/s"), ("Passive", "m")]
    columns += [(f"→ {t:,.0f}", "m") for t in m["targets"][1:]]
    rows = []
    for key in names:
        for w in m["winds"]:
            cell = [r for r in m["runs"] if r["motor"] == key and r["wind"] == w]
            row = [names[key], f"{w:g}", f"{cell[0]['apogee']:,.0f}"]
            row += [f"{r['apogee']:,.0f}" for r in cell[1:]]
            rows.append(row)
    cli._table(columns, rows, out, left=1)
    if m["targets"][1:]:
        out.write(
            "Columns after Passive are the apogee with the airbrakes aiming for that target.\n"
        )
    out.write(f"\nWrote {len(space.files)} playback files and {path}\n")
    return 0


# --- apogee stability ----------------------------------------------------------

_SPARK = " ▁▂▃▄▅▆▇█"


def margin_trace(s: StabilityHistory, width: int = 56) -> tuple[str, float, float]:
    """The margin over the counting window as one line of block characters.

    Returns:
        ``(line, low, high)`` with the margin range the blocks span [cal].
    """
    idx = np.flatnonzero(s.in_window)
    if idx.size < 2:
        idx = np.arange(len(s.t))
    t = np.linspace(s.t[idx[0]], s.t[idx[-1]], width)
    m = np.interp(t, s.t[idx], s.margin[idx])
    low, high = float(min(0.0, m.min())), float(m.max())
    span = high - low or 1.0
    levels = np.rint((m - low) / span * (len(_SPARK) - 2)).astype(int) + 1
    return "".join(_SPARK[int(lv)] for lv in levels), low, high


def _cmd_stability(args: argparse.Namespace, out: TextIO) -> int:
    try:
        rocket = load_rocket(args.file or cli.example_path("rocket.yaml"))
        if args.motor:
            motor, _ = resolve_motor(args.motor, _catalog(args))
            rocket = rocket.with_motor(motor)
        site = _site(args)
        if rocket.airbrakes is not None:
            rocket = rocket.with_target(None)
        flight = simulate(rocket, site, dt=args.dt)
    except (
        FileNotFoundError,
        NotADirectoryError,
        RocketFileError,
        MotorNotFoundError,
        FlightError,
        ValueError,
    ) as exc:
        return cli._error(exc)
    s = stability_history(flight)
    flown = rocket.motor
    assert flown is not None
    out.write(f"{rocket.name}  ·  {flown.manufacturer} {flown.designation}\n")
    out.write(cli._site_description(site) + "\n\n")

    d_mm = s.diameter * 1000
    rows = []
    marks: list[tuple[str, float]] = [("Liftoff", 0.0)]
    marks += [(e.name, e.time) for e in flight.events if e.time <= flight.time_to_apogee + 1e-6]
    q, t_q, _ = s.max_q
    marks.append(("Max dynamic pressure", t_q))
    low = s.minimum
    marks.append(("Lowest margin", low.t))
    marks.sort(key=lambda m: m[1])
    seen: set[int] = set()
    for name, t in marks:
        i = int(np.argmin(np.abs(s.t - t)))
        if i in seen or name.endswith(" opens"):
            continue
        seen.add(i)
        rows.append(
            [
                name,
                f"{s.t[i]:.2f}",
                f"{s.mach[i]:.2f}",
                f"{s.alpha[i]:.1f}",
                f"{s.cg[i] * 1000:,.0f}",
                f"{s.cp_static[i] * 1000:,.0f}",
                f"{s.margin[i]:.2f}",
                f"{s.margin_aoa[i]:.2f}",
            ]
        )
    cli._table(
        [
            ("", ""),
            ("Time", "s"),
            ("Mach", ""),
            ("AoA", "°"),
            ("CG", "mm"),
            ("CP", "mm"),
            ("Margin", "cal"),
            ("with AoA", "cal"),
        ],
        rows,
        out,
        left=1,
    )
    out.write(
        f"CG and CP are aft of the nose tip; 1 calibre = {d_mm:.0f} mm. The last column "
        "moves the CP for the angle of attack (body lift).\n\n"
    )
    line, lo, hi = margin_trace(s)
    out.write(f"{'Margin trace':<17} {line}\n")
    window = s.t[s.in_window] if s.in_window.any() else s.t
    start, end = f"{window[0]:.1f} s", f"{window[-1]:.1f} s"
    out.write(f"{'':<17} {start}{end:>{len(line) - len(start)}}\n")
    out.write(f"{'':<17} spans {lo:.1f} to {hi:.1f} cal\n\n")
    word, notes = s.verdict()
    gust = s.minimum_with_aoa
    lines = [
        ("Rail exit", f"{s.rail_exit_margin:.2f} cal"),
        (
            "Lowest in flight",
            f"{low.margin:.2f} cal at {low.t:.2f} s (Mach {low.mach:.2f})",
        ),
        ("With AoA", f"{gust.margin:.2f} cal at {gust.t:.2f} s ({gust.alpha:.1f}° AoA)"),
        ("Burnout", f"{s.burnout_margin:.2f} cal"),
        ("Max q", f"{q / 1000:,.1f} kPa at {t_q:.2f} s"),
        ("CG travel", f"{s.cg_travel * 1000:.0f} mm forward as the propellant burns"),
        ("Verdict", word + (": " + notes[0] if notes else "")),
    ]
    lines += [("", n) for n in notes[1:]]
    width = max(len(k) for k, _ in lines)
    for label, value in lines:
        out.write(f"{label:<{width}}  {value}\n")
    out.write(
        f"\nMarginal below {MARGINAL:.0f} cal; overstable above {OVERSTABLE:.0f} cal at rail "
        "exit. The window runs from rail exit until the rocket slows below 15 m/s.\n"
    )
    if args.csv:
        try:
            with Path(args.csv).open("w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(
                    [
                        "time_s",
                        "mach",
                        "aoa_deg",
                        "cg_m",
                        "cp_m",
                        "cp_aoa_m",
                        "margin_cal",
                        "margin_aoa_cal",
                        "q_pa",
                        "counts",
                    ]
                )
                for i in range(len(s.t)):
                    w.writerow(
                        [
                            f"{s.t[i]:.3f}",
                            f"{s.mach[i]:.4f}",
                            f"{s.alpha[i]:.3f}",
                            f"{s.cg[i]:.5f}",
                            f"{s.cp_static[i]:.5f}",
                            f"{s.cp[i]:.5f}",
                            f"{s.margin[i]:.4f}",
                            f"{s.margin_aoa[i]:.4f}",
                            f"{s.q[i]:.1f}",
                            int(s.in_window[i]),
                        ]
                    )
        except OSError as exc:
            return cli._error(f"cannot write {args.csv}: {exc.strerror or exc}")
        out.write(f"Wrote {len(s.t):,} steps to {args.csv}\n")
    return 0


# --- Parsers -------------------------------------------------------------------


def _add_motor_dir(cmd: argparse.ArgumentParser) -> None:
    cmd.add_argument(
        "--motor-dir",
        action="append",
        metavar="DIR",
        help="also read .eng and .rse files from DIR (repeatable; APOGEE_MOTOR_PATH works too)",
    )


def add_parsers(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    """Add ``motors``, ``pick``, ``stability`` and ``import`` to the ``apogee`` parser."""
    mots = sub.add_parser(
        "motors",
        help="search the motor catalogue",
        description="List certified motors bundled with Apogee plus any in your own "
        "folders, filtered by name, impulse class, diameter, maker or fit.",
        epilog="examples:  apogee motors   ·   apogee motors --class L   ·   "
        "apogee motors cesaroni --diameter 54   ·   apogee motors --fits my_rocket.yaml",
    )
    mots.add_argument("query", nargs="*", metavar="WORD", help="words in the motor's name")
    mots.add_argument(
        "--class", dest="impulse_class", nargs="+", metavar="LETTER", help="impulse class(es)"
    )
    mots.add_argument("--diameter", type=_diameter, metavar="D", help="case diameter, e.g. 54")
    mots.add_argument("--maker", metavar="NAME", help="manufacturer, e.g. Cesaroni or AT")
    mots.add_argument("--fits", metavar="ROCKET", help="only motors that fit this rocket's mount")
    mots.add_argument("--csv", action="store_true", help="write CSV instead of a table")
    _add_motor_dir(mots)
    mots.set_defaults(handler=_cmd_motors)

    pick = sub.add_parser(
        "pick",
        help="fly every motor that fits and rank them",
        description="Fly each catalogue motor that fits the rocket's mount through the full "
        "6-DOF simulation and rank them by apogee, or by closeness to --target, with "
        "thrust-to-weight, rail-exit speed and stability checks.",
        epilog="examples:  apogee pick   ·   apogee pick my_rocket.yaml --target 3000   ·   "
        "apogee pick --class L M --wind 6 --ceiling 18000ft --csv picks.csv",
    )
    pick.add_argument(
        "file", metavar="ROCKET", nargs="?", help="rocket description (.yaml); default: example"
    )
    pick.add_argument("--query", nargs="+", metavar="WORD", help="only motors matching words")
    pick.add_argument(
        "--class", dest="impulse_class", nargs="+", metavar="LETTER", help="impulse class(es)"
    )
    pick.add_argument("--maker", metavar="NAME", help="manufacturer, e.g. AeroTech")
    pick.add_argument(
        "--target", type=cli.parse_altitude, metavar="ALT", help="apogee to aim for, e.g. 3000"
    )
    pick.add_argument(
        "--ceiling",
        type=cli.parse_altitude,
        metavar="ALT",
        help="altitude limit (waiver), e.g. 18000ft; higher flights fail",
    )
    pick.add_argument(
        "--adapters", action="store_true", help="also fly smaller motors in an adapter"
    )
    cli._add_site_arguments(pick)
    pick.add_argument(
        "--dt", type=float, default=0.02, metavar="S", help="6-DOF time step (default: 0.02)"
    )
    pick.add_argument(
        "--workers", type=cli._positive_int, metavar="N", help="processes (default: CPUs, ≤ 8)"
    )
    pick.add_argument("--csv", metavar="FILE", help="also write every flight's numbers to FILE")
    pick.add_argument(
        "-q", "--quiet", action="store_true", help="don't list the motors that don't fit"
    )
    _add_motor_dir(pick)
    pick.set_defaults(handler=_cmd_pick)

    stab = sub.add_parser(
        "stability",
        help="static margin through the whole flight",
        description="Fly the rocket and report the static margin at every step: the CG "
        "moving as the propellant burns, the CP moving with Mach number and angle of "
        "attack, the lowest margin and when, and max dynamic pressure.",
        epilog="examples:  apogee stability   ·   apogee stability my_rocket.yaml --wind 8   ·   "
        "apogee stability --motor L2200G",
    )
    stab.add_argument(
        "file", metavar="ROCKET", nargs="?", help="rocket description (.yaml); default: example"
    )
    stab.add_argument(
        "--motor", metavar="NAME", help="fly a catalogue motor or .eng/.rse file instead"
    )
    cli._add_site_arguments(stab)
    stab.add_argument(
        "--dt", type=float, default=0.01, metavar="S", help="6-DOF time step (default: 0.01)"
    )
    stab.add_argument("--csv", metavar="FILE", help="also write the margin at every step")
    _add_motor_dir(stab)
    stab.set_defaults(handler=_cmd_stability)

    exp = sub.add_parser(
        "explore",
        help="fly a grid of motors, winds and targets for the viewer",
        description="Fly the rocket on every motor, wind and airbrake target in a grid and "
        "write a playback file for each plus a designs.json manifest. The viewer's design "
        "panel re-flies the rocket from these files without running the solver.",
        epilog="examples:  apogee explore   ·   apogee explore my_rocket.yaml --winds 0 5 10 "
        "--targets 3000 3500 --out designs   ·   apogee explore --motors M1670 L2200G",
    )
    exp.add_argument(
        "file",
        metavar="ROCKET",
        nargs="?",
        help="rocket description (.yaml or .ork); default: the Kestrel AB example",
    )
    exp.add_argument(
        "--motors",
        nargs="+",
        metavar="NAME",
        help="motors to fly (default: every catalogue motor that fits without an adapter)",
    )
    exp.add_argument(
        "--winds",
        nargs="+",
        type=cli._non_negative,
        default=[0.0, 4.0, 8.0],
        metavar="M/S",
        help="wind speeds 10 m above the pad (default: 0 4 8)",
    )
    exp.add_argument(
        "--targets",
        nargs="+",
        type=cli.parse_altitude,
        metavar="ALT",
        help="apogees for the airbrakes to aim for; a passive flight is always flown too",
    )
    exp.add_argument(
        "--out",
        default="designs",
        metavar="DIR",
        help="folder for the manifest and flights (default: designs)",
    )
    cli._add_site_arguments(exp, wind=False)
    exp.add_argument(
        "--dt", type=float, default=0.01, metavar="S", help="6-DOF time step (default: 0.01)"
    )
    exp.add_argument(
        "--workers", type=cli._positive_int, metavar="N", help="processes (default: CPUs, ≤ 8)"
    )
    _add_motor_dir(exp)
    exp.set_defaults(handler=_cmd_explore)

    imp = sub.add_parser(
        "import",
        help="translate an OpenRocket design (.ork) into a rocket file",
        description="Read an OpenRocket design (zipped or plain .ork) into Apogee's rocket "
        "model and write it as a YAML rocket file. Lists every part it approximated or left "
        "out. Every command also reads .ork files directly, e.g. apogee simulate design.ork.",
        epilog="examples:  apogee import examples/kestrel.ork   ·   "
        "apogee import my_design.ork -o my_rocket.yaml",
    )
    imp.add_argument("file", metavar="DESIGN", help="OpenRocket design (.ork)")
    imp.add_argument(
        "-o",
        "--output",
        metavar="YAML",
        help="where to write the rocket file (default: <design>.yaml here; '-' prints it)",
    )
    imp.set_defaults(handler=_cmd_import)
