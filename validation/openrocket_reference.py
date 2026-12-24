"""Fly Kestrel and OpenRocket's own example designs in OpenRocket 23.09.

OpenRocket (https://openrocket.info) is the design tool most hobby and student
rockets are drawn in. Its aerodynamics follow S. Niskanen, *Development of an
Open Source Model Rocket Simulation Software* (M.Sc. thesis, Helsinki
University of Technology, 2009): Barrowman normal force and centre of pressure
with body lift at angle of attack, and a component drag build-up. It shares no
code with Apogee.

This script downloads the OpenRocket 23.09 release jar (GPL, so it is not part
of this repository; about 70 MB, cached in ``validation/.cache``), checks its
SHA-256, compiles ``validation/OpenRocketReference.java`` against it and runs
it headless. Needs a Java 17+ JDK on the PATH::

    python validation/openrocket_reference.py

For each design it writes ``validation/openrocket/<design>.json`` (mass, CG,
CP and normal-force slope, the drag build-up from Mach 0.05 to 2.5, the motor's
thrust curve, and a summary of each flight) and ``<design>-<case>.csv`` (the
flight every 0.1 s). The test suite and ``openrocket_report.py`` read these
files; neither needs Java or OpenRocket.

The example designs ship inside the jar. They are imported into Apogee by
``openrocket_report.py`` from the cache, with the motor curve OpenRocket used
written beside them as a RockSim ``.rse`` file, the way a user would save one
from thrustcurve.org for a motor that is not in Apogee's catalogue.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "openrocket"
CACHE = HERE / ".cache"
JAR_URL = (
    "https://github.com/openrocket/openrocket/releases/download/release-23.09/OpenRocket-23.09.jar"
)
JAR_SHA256 = "65cc0ab68a536fc33fc02a84c416725523a82745e100356efd9ff890b43bfcd0"
JAR = CACHE / "OpenRocket-23.09.jar"

# name, rail length [m], tilt from vertical [deg], rail heading [deg],
# wind [m/s, the same at every height], wind from [deg]. OpenRocket 23.09 has one
# wind speed for the whole flight, so these cases use a uniform wind.
KESTREL_CASES = ("calm,5,0,0,0,270", "windy,5,5,90,4,270", "crosswind,5,0,0,4,270")
# The motor finder's cross-check: Kestrel, calm, 5 m rail, on every catalogue motor
# that `apogee pick --adapters` flies, using OpenRocket's own thrust curve for each.
# (Apogee's catalogue name, OpenRocket's "maker/designation"): the same certified motor.
KESTREL_MOTORS = (
    ("Cesaroni K360", "Cesaroni/1281K360-13A"),
    ("AeroTech K400C", "AeroTech/K400C"),
    ("Cesaroni K400", "Cesaroni/1597K400-14A"),
    ("Animal Motor Works K710", "AMW/1791K710-P"),
    ("Cesaroni K650", "Cesaroni/1997K650-21A"),
    ("AeroTech K828FJ", "AeroTech/K828FJ"),
    ("Cesaroni K260", "Cesaroni/2285K260-P"),
    ("AeroTech K1000T", "AeroTech/K1000T"),
    ("Cesaroni L851", "Cesaroni/3683L851-P"),
    ("AeroTech L2200G", "AeroTech/L2200G"),
    ("AeroTech M650W", "AeroTech/M650W"),
    ("Cesaroni M1670", "Cesaroni/6026M1670-P"),
)
MOTOR_CASES = tuple(f"motor:{name},5,0,0,0,270,{spec}" for name, spec in KESTREL_MOTORS)
EXAMPLE_CASES = ("calm,1,0,0,0,270", "windy,1,0,0,4,270")
EXAMPLES = ("A simple model rocket", "Dual parachute deployment")


def fetch_jar() -> Path:
    """Download the OpenRocket jar once and check it is the published release."""
    CACHE.mkdir(exist_ok=True)
    if not JAR.exists():
        print(f"downloading {JAR_URL}")
        with urllib.request.urlopen(JAR_URL, timeout=120) as r, JAR.open("wb") as f:
            shutil.copyfileobj(r, f)
    digest = hashlib.sha256(JAR.read_bytes()).hexdigest()
    if digest != JAR_SHA256:
        JAR.unlink()
        sys.exit(f"{JAR.name}: checksum {digest} does not match the 23.09 release; try again")
    return JAR


def compile_harness(jar: Path) -> Path:
    """Compile OpenRocketReference.java into the cache."""
    classes = CACHE / "classes"
    classes.mkdir(exist_ok=True)
    src = HERE / "OpenRocketReference.java"
    subprocess.run(
        ["javac", "-cp", str(jar), "-d", str(classes), str(src)], check=True, capture_output=True
    )
    return classes


def extract_examples(jar: Path) -> list[Path]:
    """OpenRocket's example designs, copied out of the jar into the cache."""
    folder = CACHE / "examples"
    folder.mkdir(exist_ok=True)
    paths = []
    with zipfile.ZipFile(jar) as z:
        for name in EXAMPLES:
            target = folder / f"{name}.ork"
            target.write_bytes(z.read(f"datafiles/examples/{name}.ork"))
            paths.append(target)
    return paths


def run(jar: Path, classes: Path, design: Path, cases: tuple[str, ...]) -> dict[str, object]:
    """Fly one design in OpenRocket; returns its JSON."""
    cp = f"{jar}{':' if sys.platform != 'win32' else ';'}{classes}"
    cmd = ["java", "-Djava.awt.headless=true", "-cp", cp, "OpenRocketReference"]
    proc = subprocess.run(
        [*cmd, str(design), str(OUT), *cases], capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        tail = "\n".join(proc.stdout.splitlines()[-15:] + proc.stderr.splitlines()[-15:])
        sys.exit(f"OpenRocket failed on {design.name}:\n{tail}")
    result: dict[str, object] = json.loads((OUT / f"{design.stem}.json").read_text())
    return result


def write_rse(motor: dict[str, object], folder: Path) -> Path:
    """Save OpenRocket's thrust curve as a RockSim .rse file beside a design."""
    times = [float(t) for t in motor["time"]]  # type: ignore[attr-defined]
    thrust = [float(f) for f in motor["thrust"]]  # type: ignore[attr-defined]
    # "H999N" as the design names it; OpenRocket's long form ("6026M1670-P") starts
    # with the total impulse, so fall back to the common name for those.
    designation = str(motor["designation"])
    code = designation if designation[:1].isalpha() else str(motor["common_name"])
    attrs = {
        "code": code,
        "mfg": str(motor["manufacturer"]),
        "dia": f"{float(motor['diameter']) * 1000:.3f}",  # type: ignore[arg-type]
        "len": f"{float(motor['length']) * 1000:.3f}",  # type: ignore[arg-type]
        "initWt": f"{float(motor['launch_mass']) * 1000:.3f}",  # type: ignore[arg-type]
        "propWt": (
            f"{(float(motor['launch_mass']) - float(motor['burnout_mass'])) * 1000:.3f}"  # type: ignore[arg-type]
        ),
        "delays": "0",
    }
    head = " ".join(f"{k}={quoteattr(v)}" for k, v in attrs.items())
    rows = "\n".join(
        f'      <eng-data t="{t:.4f}" f="{f:.3f}"/>' for t, f in zip(times, thrust, strict=True)
    )
    text = (
        "<engine-database>\n  <engine-list>\n"
        f"    <engine {head}>\n"
        "     <comments>Thrust curve as OpenRocket 23.09 flew it.</comments>\n"
        f"     <data>\n{rows}\n     </data>\n    </engine>\n  </engine-list>\n</engine-database>\n"
    )
    path = folder / f"{code}.rse"
    path.write_text(text, encoding="utf-8")
    return path


def main() -> None:
    """Fly every design and write the reference files."""
    jar = fetch_jar()
    classes = compile_harness(jar)
    OUT.mkdir(exist_ok=True)
    kestrel = run(jar, classes, ROOT / "examples" / "kestrel.ork", KESTREL_CASES + MOTOR_CASES)
    print(f"Kestrel: apogee {kestrel['flights']['calm']['apogee']:.1f} m")  # type: ignore[index]
    for design in extract_examples(jar):
        result = run(jar, classes, design, EXAMPLE_CASES)
        if result.get("motor"):
            write_rse(result["motor"], design.parent)  # type: ignore[arg-type]
        print(f"{design.stem}: apogee {result['flights']['calm']['apogee']:.1f} m")  # type: ignore[index]


if __name__ == "__main__":
    main()
