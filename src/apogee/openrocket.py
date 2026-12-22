"""Read OpenRocket designs (``.ork``) into Apogee's rocket description.

OpenRocket saves a design as XML, usually zipped together with thrust curves
and a preview image (older versions gzip it, hand-written files are plain).
:func:`read_ork` turns that XML into the same document a rocket YAML file
holds, so an OpenRocket design flies in Apogee without retyping, and
:meth:`OrkImport.yaml` writes it out as a YAML file you can keep editing::

    >>> from apogee.cli import example_path
    >>> imported = read_ork(example_path("kestrel.ork"))
    >>> imported.design["name"], imported.design["motor"]["name"]
    ('Kestrel', 'Cesaroni M1670')
    >>> rocket = imported.rocket()
    >>> round(rocket.length, 3)
    2.52

What carries over
-----------------
Nose cone (shape, size, wall, material, shoulder), body tubes, inner tubes
and couplers, centering rings, bulkheads and engine blocks, trapezoidal fins,
parachutes (with their deployment altitude and a mass worked out from canopy
and shroud lines when OpenRocket would compute it), mass components and shock
cords, every mass override, the surface finish and the motor of the default
configuration (from Apogee's catalogue).

Where Apogee's model is simpler, the importer says so in :attr:`OrkImport.notes`
instead of guessing quietly: elliptical and freeform fins become the
trapezoid with the same root chord, span and area; a part that crosses a tube
joint, or sits inside the nose cone, is kept as its mass at its centre of
gravity; an override of a whole assembly's mass becomes ballast at that
assembly's centre of gravity. Launch lugs and rail buttons are left out (a
few grams; their drag is not modelled). Transitions, more than one stage and
side boosters are refused with a clear message.

Units: OpenRocket stores SI (metres, kilograms, kg/m³; surface densities in
kg/m², line densities in kg/m), positions as ``axialoffset`` with a method
(``top``, ``bottom``, ``middle``, ``absolute``). The format is described by
the OpenRocket source (``core/.../file/openrocket/importt``) and its user
guide; no OpenRocket code is used here.
"""

from __future__ import annotations

import gzip
import io
import math
import os
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from apogee.motors import MotorCatalog, MotorNotFoundError
from apogee.rocket import MATERIALS, Rocket, RocketFileError, rocket_from_dict

__all__ = ["OrkFileError", "OrkImport", "ork_from_xml", "read_ork"]

Element = ET.Element

# OpenRocket's surface finishes, as Apogee names them.
_FINISHES = {
    "polished": "polished",
    "finishpolished": "polished",
    "smooth": "smooth_paint",
    "normal": "regular_paint",
    "unfinished": "unfinished",
    "rough": "rough",
}

_INTERNAL = {
    "innertube",
    "tubecoupler",
    "centeringring",
    "bulkhead",
    "engineblock",
    "parachute",
    "streamer",
    "masscomponent",
    "shockcord",
}
_FINS = {"trapezoidfinset", "ellipticalfinset", "freeformfinset"}
_SKIPPED = {"launchlug", "railbutton"}


class OrkFileError(RocketFileError):
    """An ``.ork`` file that cannot be read, or holds a design Apogee cannot fly."""


@dataclass
class OrkImport:
    """An OpenRocket design translated into Apogee's rocket description.

    Attributes:
        design: The rocket document, as :func:`apogee.rocket.rocket_from_dict`
            takes it (and as a rocket YAML file holds it).
        notes: What was approximated or left out, one sentence each.
        source: Name of the ``.ork`` file.
        creator: The program that wrote it, e.g. ``"OpenRocket 23.09"``.
        base_dir: Folder of the ``.ork`` file; a motor found there as an
            ``.eng`` or ``.rse`` file is referenced relative to it.
    """

    design: dict[str, Any]
    notes: list[str] = field(default_factory=list)
    source: str = "design.ork"
    creator: str = "OpenRocket"
    base_dir: Path | None = None

    def rocket(self) -> Rocket:
        """Build the rocket; the import notes join its warnings."""
        rocket = rocket_from_dict(self.design, self.base_dir)
        extra = tuple(f"from {self.source}: {n}" for n in self.notes)
        return _with_warnings(rocket, extra)

    def yaml(self, relative_to: Path | None = None) -> str:
        """The design as a rocket YAML file, headed by the import notes.

        Args:
            relative_to: Folder the YAML file will be saved in; a motor file
                next to the ``.ork`` is referenced from there.
        """
        design = self.design
        motor = design.get("motor")
        if isinstance(motor, dict) and "file" in motor and self.base_dir is not None:
            path = (self.base_dir / str(motor["file"])).resolve()
            where = (relative_to or self.base_dir).resolve()
            try:
                rel = os.path.relpath(path, where)
            except ValueError:  # another drive on Windows
                rel = str(path)
            design = {**design, "motor": {**motor, "file": Path(rel).as_posix()}}
        head = [
            f"# Imported from {self.source} ({self.creator}) by `apogee import`.",
            "# Lengths, masses and densities are as OpenRocket stored them.",
        ]
        if self.notes:
            head.append("#")
            head.append("# Check these before you trust a flight:")
            for n in self.notes:
                head.extend(_wrap(n, "#   - ", "#     "))
        body = yaml.safe_dump(design, sort_keys=False, allow_unicode=True, width=88)
        return "\n".join(head) + "\n\n" + body


def _with_warnings(rocket: Rocket, extra: tuple[str, ...]) -> Rocket:
    from dataclasses import replace

    return replace(rocket, warnings=(*rocket.warnings, *extra))


def _wrap(text: str, first: str, rest: str, width: int = 88) -> list[str]:
    words, lines, line = text.split(), [], first
    for w in words:
        if len(line) + len(w) + 1 > width and line.strip("# -"):
            lines.append(line.rstrip())
            line = rest
        line += w + " "
    lines.append(line.rstrip())
    return lines


# --- Reading the file ------------------------------------------------------------


def _xml_bytes(data: bytes, name: str) -> bytes:
    """The design XML from a zipped, gzipped or plain ``.ork``."""
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = [n for n in z.namelist() if n.lower().endswith(".ork")]
                names = names or [n for n in z.namelist() if n.lower().endswith(".xml")]
                if not names:
                    raise OrkFileError(f"{name}: the zip archive holds no rocket.ork design")
                return z.read(names[0])
        except zipfile.BadZipFile as exc:
            raise OrkFileError(f"{name}: damaged zip archive ({exc})") from None
    if data[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(data)
        except OSError as exc:
            raise OrkFileError(f"{name}: damaged gzip file ({exc})") from None
    return data


def read_ork(path: str | Path) -> OrkImport:
    """Read an OpenRocket design file (zipped, gzipped or plain XML).

    Raises:
        FileNotFoundError: If the file does not exist.
        OrkFileError: If it is not an OpenRocket design, or holds parts
            Apogee cannot fly (the message says which and why).
    """
    p = Path(path)
    try:
        data = p.read_bytes()
    except FileNotFoundError:
        raise FileNotFoundError(f"OpenRocket file not found: {p}") from None
    return ork_from_xml(_xml_bytes(data, p.name), p.name, base_dir=p.parent)


def ork_from_xml(
    xml: str | bytes, name: str = "design.ork", *, base_dir: Path | None = None
) -> OrkImport:
    """Translate OpenRocket design XML (see :func:`read_ork`).

    Args:
        xml: The design XML.
        name: File name, for messages.
        base_dir: Folder searched for ``.eng`` / ``.rse`` thrust curves of
            motors that are not in the catalogue. OpenRocket stores a motor
            only by maker, designation and a digest of its curve, so the curve
            itself has to come from the catalogue or from a file beside the design.
    """
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise OrkFileError(f"{name} is not an OpenRocket design (bad XML: {exc})") from None
    if root.tag != "openrocket" or root.find("rocket") is None:
        raise OrkFileError(f"{name} is not an OpenRocket design (no <openrocket><rocket>)")
    return _Translator(root, name, base_dir).run()


# --- Small XML helpers -----------------------------------------------------------


def _text(el: Element | None, tag: str, default: str = "") -> str:
    if el is None:
        return default
    child = el.find(tag)
    return default if child is None or child.text is None else child.text.strip()


def _num(el: Element, tag: str, default: float | None = None) -> float:
    """A number, reading OpenRocket's ``auto 0.0283`` as the value after ``auto``."""
    raw = _text(el, tag)
    if raw.startswith("auto"):
        raw = raw[4:].strip()
    if not raw:
        if default is None:
            raise OrkFileError(f"<{el.tag}> {_name(el)!r} has no <{tag}>")
        return default
    try:
        return float(raw)
    except ValueError:
        raise OrkFileError(f"<{el.tag}> {_name(el)!r}: <{tag}> is {raw!r}, not a number") from None


def _is_auto(el: Element, tag: str) -> bool:
    return _text(el, tag).startswith("auto")


def _name(el: Element) -> str:
    return _text(el, "name", el.tag)


def _children(el: Element) -> list[Element]:
    sub = el.find("subcomponents")
    return [] if sub is None else list(sub)


def _density(el: Element, tag: str = "material") -> tuple[float, str]:
    m = el.find(tag)
    if m is None:
        return 0.0, ""
    try:
        return float(m.get("density", "0")), (m.text or "").strip()
    except ValueError:
        return 0.0, (m.text or "").strip()


def _mm(x: float) -> str:
    v = round(x * 1000.0, 2)
    return f"{v:g}mm"


def _g(x: float) -> str:
    return f"{round(x * 1000.0, 2):g}g"


def _material(el: Element) -> dict[str, Any]:
    """``material: fiberglass`` when OpenRocket's matches one of Apogee's, else ``density``."""
    rho, label = _density(el)
    key = label.lower().split("(")[0].strip().replace("fibreglass", "fiberglass")
    if key in MATERIALS and abs(MATERIALS[key] - rho) <= 0.005 * MATERIALS[key]:
        return {"material": key}
    if rho <= 0.0:
        raise OrkFileError(f"<{el.tag}> {_name(el)!r} has no material density")
    return {"density": f"{rho:g}kg/m3"}


# --- Translation -----------------------------------------------------------------


@dataclass
class _Tube:
    """A body tube being built: its YAML entry and where it sits."""

    entry: dict[str, Any]
    x: float
    length: float
    inner_radius: float
    name: str


@dataclass
class _Group:
    """A whole-assembly mass override to settle once the rocket is built."""

    name: str
    mass: float
    element: Element  # every part translated from inside it belongs to the group


class _Translator:
    def __init__(self, root: Element, source: str, base_dir: Path | None = None) -> None:
        self.root = root
        self.source = source
        self.base_dir = base_dir
        self.notes: list[str] = []
        self.tubes: list[_Tube] = []
        self.finishes: Counter[str] = Counter()
        self.groups: list[_Group] = []
        self.spec_of: dict[int, int] = {}  # id(OpenRocket element) -> id(YAML spec)
        self.pending: list[tuple[Element, float, float]] = []  # (element, abs x, length)
        self.motor: dict[str, Any] | None = None
        self.shell_radius: dict[int, float] = {}  # id(nose or body tube) -> outer radius

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    # -- the whole design ------------------------------------------------------

    def run(self) -> OrkImport:
        rocket = self.root.find("rocket")
        assert rocket is not None
        creator = self.root.get("creator") or f"OpenRocket file {self.root.get('version', '')}"
        stages = [c for c in _children(rocket) if c.tag == "stage"]
        others = [c for c in _children(rocket) if c.tag != "stage"]
        if len(stages) != 1 or others:
            names = ", ".join(_name(s) for s in stages) or "none"
            raise OrkFileError(
                f"{self.source}: Apogee flies single-stage rockets; this design has "
                f"{len(stages)} stages ({names}). Save one stage as its own design to import it."
            )
        default_config = next(
            (
                m.get("configid")
                for m in rocket.findall("motorconfiguration")
                if m.get("default") == "true"
            ),
            None,
        )
        self.default_config = default_config
        stage = stages[0]
        self._group(stage, "the stage")
        self._group(rocket, "the rocket")
        components = self._external(stage)
        design: dict[str, Any] = {"name": _text(rocket, "name", "Imported rocket")}
        comment = " ".join(_text(rocket, "comment").split())
        if comment:
            design["description"] = comment if len(comment) <= 160 else comment[:157] + "..."
        if self.finishes:
            design["finish"] = self.finishes.most_common(1)[0][0]
        if self.motor is not None:
            design["motor"] = self.motor
        design["components"] = components
        self._settle_groups(design)
        return OrkImport(
            design=design,
            notes=self.notes,
            source=self.source,
            creator=creator,
            base_dir=self.base_dir,
        )

    def _group(self, el: Element, what: str) -> None:
        """Note an override of a whole assembly's mass, and overrides Apogee ignores."""
        whole = _text(el, "overridesubcomponentsmass") == "true" and _children(el)
        if _text(el, "overridemass") and whole:
            self.groups.append(_Group(f"{_name(el)} ({what})", _num(el, "overridemass"), el))
        if _text(el, "overridecg"):
            self.note(f"{_name(el)}: OpenRocket's CG override is ignored; Apogee works the CG out")
        if _text(el, "overridecd"):
            self.note(f"{_name(el)}: OpenRocket's Cd override is ignored; Apogee works drag out")

    def _external(self, stage: Element) -> list[dict[str, Any]]:
        parts = _children(stage)
        if not parts or parts[0].tag != "nosecone":
            raise OrkFileError(f"{self.source}: the design must start with a nose cone")
        out: list[dict[str, Any]] = []
        x = 0.0
        nose_children: list[tuple[Element, float, float]] = []
        outer = self._outer_radii(parts)
        self.shell_radius = outer
        for el in parts:
            tag = el.tag
            if tag == "nosecone":
                entry, length = self._nose(el, outer[id(el)])
                out.append({"nose_cone": entry})
                self.spec_of[id(el)] = id(entry)
                self._group(el, "nose cone")
                nose_children += [(c, 0.0, length) for c in _children(el)]
                self._shoulder(el, length)
                x = length
            elif tag == "bodytube":
                tube = self._tube(el, x, outer[id(el)])
                out.append({"body_tube": tube.entry})
                self.spec_of[id(el)] = id(tube.entry)
                self.tubes.append(tube)
                for c in _children(el):
                    self._internal(c, tube.x, tube.length, tube)
                x += tube.length
            elif tag == "transition":
                raise OrkFileError(
                    f"{self.source}: {_name(el)!r} is a transition; Apogee models an airframe "
                    "of one diameter behind the nose and cannot fly it yet"
                )
            elif tag in ("podset", "parallelstage", "boosterset"):
                raise OrkFileError(
                    f"{self.source}: {_name(el)!r} holds side pods or boosters, which "
                    "Apogee does not model"
                )
            else:
                self.note(f"{_name(el)} (<{tag}>) on the outside of the rocket is left out")
        if not self.tubes:
            raise OrkFileError(f"{self.source}: the design has no body tube behind the nose")
        for c, x0, length in nose_children:
            self._internal(c, x0, length, None)
        for el, ax, length in self.pending:
            self._place(el, ax, length)
        return out

    # -- external parts ----------------------------------------------------------

    @staticmethod
    def _outer_radii(parts: list[Element]) -> dict[int, float]:
        """Each nose and body tube's outer radius, with OpenRocket's ``auto`` resolved.

        An automatic radius matches the part in front (a body tube takes the
        nose's or the previous tube's aft radius); a nose with an automatic aft
        radius matches the first tube behind it. The number OpenRocket stores
        after ``auto`` is only the last value it showed and can be stale, so it
        is used only when there is nothing to match.
        """
        tag_of = {"nosecone": "aftradius", "bodytube": "radius"}
        shell = [el for el in parts if el.tag in tag_of]
        radii: dict[int, float] = {}
        fixed = {
            id(el): _num(el, tag_of[el.tag]) for el in shell if not _is_auto(el, tag_of[el.tag])
        }
        prev: float | None = None
        for i, el in enumerate(shell):
            if id(el) in fixed:
                r = fixed[id(el)]
            elif prev is not None:
                r = prev
            else:
                after = next((fixed[id(e)] for e in shell[i + 1 :] if id(e) in fixed), None)
                r = after if after is not None else _num(el, tag_of[el.tag])
            radii[id(el)] = r
            prev = r
        return radii

    def _finish(self, el: Element) -> None:
        f = _text(el, "finish")
        if f:
            self.finishes[_FINISHES.get(f.lower(), "regular_paint")] += 1

    def _nose(self, el: Element, radius: float) -> tuple[dict[str, Any], float]:
        self._finish(el)
        length = _num(el, "length")
        shape = _text(el, "shape", "ogive").lower()
        k = _num(el, "shapeparameter", 0.0)
        name = _name(el)
        if shape == "haack":
            apogee_shape = "von_karman" if k < 1 / 6 else "lv_haack"
            if min(abs(k), abs(k - 1 / 3)) > 0.02:
                self.note(f"{name}: Haack C = {k:g} flown as the nearest of C = 0 and 1/3")
        elif shape == "ogive":
            apogee_shape = "ogive"
            if k < 0.98:
                self.note(f"{name}: secant ogive (shape parameter {k:g}) flown as a tangent ogive")
        elif shape in ("conical", "ellipsoid"):
            apogee_shape = shape
        elif shape == "parabolic":
            apogee_shape = "parabolic"
            if abs(k - 1.0) > 0.02:
                self.note(f"{name}: parabolic series K = {k:g} flown as a full parabola (K = 1)")
        elif shape == "power":
            apogee_shape = "parabolic" if k >= 0.6 else "ellipsoid"
            self.note(f"{name}: power series n = {k:g} flown as {apogee_shape.replace('_', ' ')}")
        else:
            apogee_shape = "ogive"
            self.note(f"{name}: shape {shape!r} flown as a tangent ogive")
        if _text(el, "isflipped") == "true":
            raise OrkFileError(f"{self.source}: {name!r} is flipped; Apogee needs it at the front")
        entry: dict[str, Any] = {
            "name": name,
            "shape": apogee_shape,
            "length": _mm(length),
            "diameter": _mm(2 * radius),
            "thickness": _mm(_num(el, "thickness", radius)),
            **_material(el),
        }
        self._override(el, entry)
        return entry, length

    def _shoulder(self, el: Element, nose_length: float) -> None:
        length = _num(el, "aftshoulderlength", 0.0)
        if length <= 0.0:
            return
        radius = _num(el, "aftshoulderradius", 0.0)
        wall = _num(el, "aftshoulderthickness", 0.0)
        if radius <= 0.0 or wall <= 0.0:
            return
        # the shoulder is a short tube that slides into the first body tube
        shoulder = ET.Element("tubecoupler")
        ET.SubElement(shoulder, "name").text = f"{_name(el)} shoulder"
        ET.SubElement(shoulder, "length").text = str(length)
        ET.SubElement(shoulder, "outerradius").text = str(radius)
        ET.SubElement(shoulder, "thickness").text = str(wall)
        mat = el.find("material")
        if mat is not None:
            shoulder.append(mat)
        self.pending.append((shoulder, nose_length, length))
        if _text(el, "aftshouldercapped") == "true":
            cap = ET.Element("bulkhead")
            ET.SubElement(cap, "name").text = f"{_name(el)} shoulder cap"
            ET.SubElement(cap, "length").text = str(wall)
            ET.SubElement(cap, "outerradius").text = str(radius - wall)
            if mat is not None:
                cap.append(mat)
            self.pending.append((cap, nose_length + length - wall, wall))

    def _tube(self, el: Element, x: float, radius: float) -> _Tube:
        self._finish(el)
        self._group(el, "body tube")
        length = _num(el, "length")
        wall = _num(el, "thickness")
        entry: dict[str, Any] = {
            "name": _name(el),
            "length": _mm(length),
            "diameter": _mm(2 * radius),
            "thickness": _mm(wall),
            **_material(el),
        }
        self._override(el, entry)
        mm = el.find("motormount")
        if mm is not None:
            self.note(
                f"{_name(el)} is the motor mount itself; the motor sits flush with its aft end"
            )
            self._motor(mm, el)
        return _Tube(entry, x, length, radius - wall, _name(el))

    def _override(self, el: Element, entry: dict[str, Any]) -> None:
        """A part's own mass override (assembly overrides are settled at the end)."""
        if not _text(el, "overridemass"):
            return
        whole = _text(el, "overridesubcomponentsmass") == "true" and _children(el)
        if not whole:
            entry["mass"] = _g(_num(el, "overridemass"))

    # -- internal parts ----------------------------------------------------------

    def _length_of(self, el: Element) -> float:
        tag = el.tag
        if tag in _FINS:
            return _num(el, "rootchord", 0.0) if tag != "freeformfinset" else _freeform(el)[0]
        if tag in ("parachute", "streamer", "masscomponent", "shockcord"):
            return _num(el, "packedlength", 0.0)
        return _num(el, "length", 0.0)

    def _internal(self, el: Element, px: float, plen: float, tube: _Tube | None) -> None:
        """Work out where ``el`` sits, then emit it (children of a part go with it)."""
        length = self._length_of(el)
        method, value = "top", 0.0
        ao = el.find("axialoffset")
        pos = el.find("position")
        if ao is not None and ao.text:
            method, value = ao.get("method", "top"), float(ao.text)
        elif pos is not None and pos.text:
            method, value = pos.get("type", "top"), float(pos.text)
        if method == "bottom":
            ax = px + plen - length + value
        elif method == "middle":
            ax = px + (plen - length) / 2 + value
        elif method == "absolute":
            ax = value
        else:
            ax = px + value
        if el.tag in _FINS:
            if tube is None:
                self.note(f"{_name(el)}: fins must sit on a body tube; left out")
                return
            self._fins(el, tube, ax - tube.x)
            return
        if el.tag in _SKIPPED:
            self.note(f"{_name(el)} left out (a few grams; its drag is not modelled)")
            return
        if el.tag not in _INTERNAL:
            self.note(f"{_name(el)} (<{el.tag}>) is not a part Apogee models; left out")
            return
        self._group(el, "assembly")
        count = (
            int(_num(el, "instancecount", 1))
            if el.tag in ("centeringring", "bulkhead", "engineblock")
            else 1
        )
        gap = _num(el, "instanceseparation", 0.0)
        for k in range(max(1, count)):
            self.pending.append((el, ax + k * gap, length))
        for c in _children(el):
            self._internal(c, ax, length, None)

    def _place(self, el: Element, ax: float, length: float) -> None:
        """Put a part in the body tube that holds it, or keep its mass at its CG."""
        eps = 1e-6
        home = next(
            (t for t in self.tubes if ax >= t.x - eps and ax + length <= t.x + t.length + eps),
            None,
        )
        if home is not None:
            entry = self._part(el, home)
            if entry is None:
                return
            _, spec = next(iter(entry.items()))
            spec["position"] = _mm(max(0.0, min(ax - home.x, home.length - length)))
            home.entry.setdefault("contents", []).append(entry)
            self.spec_of.setdefault(id(el), id(spec))
            return
        last = self.tubes[-1]
        tail = last.x + last.length
        if (
            el.tag in ("innertube", "tubecoupler")
            and last.x - eps <= ax < tail
            and ax + length > tail + eps
        ):
            # a motor tube that sticks out of the tail: trim it, and the motor sticks out too
            out = ax + length - tail
            self.note(
                f"{_name(el)} sticks {out * 1000:.0f} mm out of the tail; trimmed to end there "
                "(the motor overhang grows to match)"
            )
            trimmed = ET.Element(el.tag)
            for child in el:
                trimmed.append(child)
            trimmed.find("length").text = str(length - out)  # type: ignore[union-attr]
            self._place(trimmed, ax, length - out)
            self.spec_of[id(el)] = self.spec_of.get(id(trimmed), 0)
            if trimmed.find("motormount") is not None and self.motor is not None:
                was = self.motor.get("overhang", "0mm")
                self.motor["overhang"] = _mm(float(was.removesuffix("mm")) / 1000 + out)
            return
        mass = self._mass(el)
        if mass <= 0.0:
            return
        cg = ax + length / 2
        tube = next((t for t in self.tubes if t.x - eps <= cg <= t.x + t.length + eps), None)
        if tube is None:
            tube = self.tubes[0]
            cg = tube.x
            where = "inside the nose cone"
        else:
            where = "across a tube joint"
        self.note(
            f"{_name(el)} sits {where}; kept as its mass ({mass * 1000:.0f} g) at its centre "
            f"of gravity in {tube.name}"
        )
        spec = {"name": _name(el), "mass": _g(mass), "position": _mm(cg - tube.x)}
        tube.entry.setdefault("contents", []).append({"mass": spec})
        self.spec_of.setdefault(id(el), id(spec))
        if el.tag == "parachute":
            self.note(f"{_name(el)}: a parachute kept as a mass does not open in the flight")

    def _part(self, el: Element, tube: _Tube) -> dict[str, Any] | None:
        tag, name = el.tag, _name(el)
        spec: dict[str, Any] = {"name": name}
        if tag in ("innertube", "tubecoupler"):
            outer = self._outer(el)
            spec.update(
                length=_mm(_num(el, "length")),
                diameter=_mm(2 * outer),
                thickness=_mm(_num(el, "thickness")),
                **_material(el),
            )
            mm = el.find("motormount")
            if mm is not None:
                spec["motor_mount"] = True
                self._motor(mm, el)
            self._override(el, spec)
            kind = "inner_tube"
        elif tag in ("centeringring", "engineblock", "bulkhead"):
            spec["thickness"] = _mm(_num(el, "length"))
            ring_outer = self._ring_outer(el)
            if ring_outer is not None:
                spec["diameter"] = _mm(2 * ring_outer)
            hole = 0.0 if tag == "bulkhead" else self._ring_hole(el, ring_outer)
            if hole > 0.0:
                spec["inner_diameter"] = _mm(2 * hole)
            spec.update(_material(el))
            self._override(el, spec)
            kind = "ring" if hole > 0.0 else "bulkhead"
        elif tag == "parachute":
            deploy = self._deploy(el)
            if deploy is None:
                return None
            cd = 0.8 if _is_auto(el, "cd") else _num(el, "cd", 0.8)
            spec.update(
                diameter=_mm(_num(el, "diameter")),
                cd=round(cd, 3),
                mass=_g(self._mass(el)),
                packed_length=_mm(max(_num(el, "packedlength", 0.0), 1e-3)),
                packed_diameter=_mm(2 * min(_num(el, "packedradius", 0.0), tube.inner_radius)),
                deploy=deploy,
            )
            if _num(el, "packedradius", 0.0) <= 0.0:
                del spec["packed_diameter"]
            kind = "parachute"
        elif tag in ("masscomponent", "shockcord", "streamer"):
            if tag == "streamer":
                self.note(f"{name}: streamer recovery is not modelled; kept as its mass")
            spec.update(
                mass=_g(self._mass(el)),
                length=_mm(_num(el, "packedlength", 0.0)),
                diameter=_mm(2 * _num(el, "packedradius", 0.0)),
            )
            kind = "mass"
        else:  # pragma: no cover - _INTERNAL lists every tag above
            return None
        return {kind: spec}

    def _outer(self, el: Element) -> float:
        """Outer radius of a tube or ring, filling its parent when OpenRocket says ``auto``."""
        if _text(el, "outerradius") and _text(el, "outerradius") != "auto":
            return _num(el, "outerradius")
        parent = self._parent(el)
        if parent is None:
            return 0.0
        if parent.tag in ("bodytube", "nosecone"):
            return self.shell_radius[id(parent)] - _num(parent, "thickness", 0.0)
        return self._outer(parent) - _num(parent, "thickness", 0.0)

    def _parent(self, el: Element) -> Element | None:
        return next((p for p in self.root.iter() if el in _children(p)), None)

    def _ring_outer(self, el: Element) -> float | None:
        """A ring's outer radius; ``None`` lets it fill the body tube it sits in."""
        if not _is_auto(el, "outerradius") and _text(el, "outerradius"):
            return _num(el, "outerradius")
        parent = self._parent(el)
        if parent is not None and parent.tag in ("innertube", "tubecoupler"):
            # `auto` inside a motor tube or coupler fills that tube
            return self._outer(parent) - _num(parent, "thickness", 0.0)
        return None

    def _ring_hole(self, el: Element, outer: float | None) -> float:
        if not _is_auto(el, "innerradius") and _text(el, "innerradius"):
            return _num(el, "innerradius")
        if _text(el, "thickness") and outer is not None:  # engine blocks give a wall
            return max(0.0, outer - _num(el, "thickness"))
        # `auto` fits the inner tube it centres: the motor mount, or any inner tube here
        parent = self._parent(el)
        siblings = _children(parent) if parent is not None else []
        tubes = [s for s in siblings if s.tag == "innertube"]
        mount = next((s for s in tubes if s.find("motormount") is not None), None)
        target = mount if mount is not None else (tubes[0] if tubes else None)
        if target is not None:
            return _num(target, "outerradius")
        self.note(f"{_name(el)}: ring with an automatic hole and no inner tube; made solid")
        return 0.0

    def _deploy(self, el: Element) -> str | None:
        event = _text(el, "deployevent", "apogee").lower()
        name = _name(el)
        if _num(el, "deploydelay", 0.0) > 0:
            self.note(f"{name}: deployment delay {_num(el, 'deploydelay'):g} s is ignored")
        if event == "altitude":
            return f"{_num(el, 'deployaltitude'):g}m"
        if event == "never":
            self.note(f"{name} is set never to deploy; left out")
            return None
        if event != "apogee":
            self.note(f"{name}: deploys at {event!r} in OpenRocket; Apogee opens it at apogee")
        return "apogee"

    def _fins(self, el: Element, tube: _Tube, local: float) -> None:
        name = _name(el)
        count = int(_num(el, "fincount", _num(el, "instancecount", 3)))
        thickness = _num(el, "thickness")
        if el.tag == "trapezoidfinset":
            root = _num(el, "rootchord")
            tip = _num(el, "tipchord", 0.0)
            span = _num(el, "height")
            sweep = _num(el, "sweeplength", 0.0)
        elif el.tag == "ellipticalfinset":
            root, span = _num(el, "rootchord"), _num(el, "height")
            # equal area (π/4 · c · h) with the tip centred over the root
            tip = (math.pi / 2 - 1) * root
            sweep = (root - tip) / 2
            self.note(
                f"{name}: elliptical fins flown as the trapezoid with the same root, span and area"
            )
        else:
            root, span, area, le_tip = _freeform(el)
            tip = max(0.0, 2 * area / span - root) if span > 0 else 0.0
            sweep = le_tip
            self.note(
                f"{name}: freeform fins flown as the trapezoid with the same root, span and area"
            )
        if abs(_num(el, "cant", 0.0)) > 1e-9:
            self.note(f"{name}: fin cant is ignored (Apogee flies without roll)")
        if _num(el, "tabheight", 0.0) > 0 and _num(el, "tablength", 0.0) > 0:
            self.note(f"{name}: fin tabs are not counted in the fin mass")
        if _num(el, "filletradius", 0.0) > 0:
            self.note(f"{name}: fin fillets are not counted in the fin mass")
        if not 2 <= count <= 8:
            raise OrkFileError(
                f"{self.source}: {name!r} has {count} fin(s); Apogee flies sets of 2 to 8 "
                "identical fins, so a design built from single-fin sets cannot be imported"
            )
        spec: dict[str, Any] = {
            "name": name,
            "count": count,
            "root_chord": _mm(root),
            "tip_chord": _mm(tip),
            "span": _mm(span),
            "sweep": _mm(sweep),
            "thickness": _mm(thickness),
            **_material(el),
        }
        edges = _text(el, "crosssection", "square").lower()
        if edges in ("square", "airfoil"):  # rounded is Apogee's default
            spec["cross_section"] = edges
        elif edges != "rounded":
            self.note(f"{name}: fin cross-section {edges!r} flown as rounded edges")
        self._override(el, spec)
        offset = tube.length - local - root
        if offset < -1e-6 or local < -1e-6:
            raise OrkFileError(
                f"{self.source}: {name!r} hangs off the end of {tube.name!r}; Apogee needs "
                "fins within their tube"
            )
        spec["aft_offset"] = _mm(max(0.0, offset))
        tube.entry.setdefault("contents", []).append({"fins": spec})
        self.spec_of[id(el)] = id(spec)

    def _mass(self, el: Element) -> float:
        """A part's mass [kg]: its override, or what OpenRocket would compute."""
        if _text(el, "overridemass"):
            return _num(el, "overridemass")
        tag = el.tag
        if tag in ("masscomponent",):
            return _num(el, "mass", 0.0)
        if tag == "shockcord":
            rho, _ = _density(el)
            return _num(el, "cordlength", 0.0) * rho
        if tag == "parachute":
            rho, _ = _density(el)
            line, _ = _density(el, "linematerial")
            d = _num(el, "diameter")
            canopy = math.pi * d * d / 4 * rho
            lines = _num(el, "linecount", 0.0) * _num(el, "linelength", 0.0) * line
            return canopy + lines
        if tag == "streamer":
            rho, _ = _density(el)
            return _num(el, "striplength", 0.0) * _num(el, "stripwidth", 0.0) * rho
        rho, _ = _density(el)
        length = _num(el, "length", 0.0)
        outer = self._outer(el)
        if tag in ("innertube", "tubecoupler"):
            inner = max(0.0, outer - _num(el, "thickness", 0.0))
        elif tag == "bulkhead":
            inner = 0.0
        else:
            inner = _num(el, "innerradius", 0.0)
        return math.pi * (outer * outer - inner * inner) * length * rho

    def _motor(self, mm: Element, mount: Element) -> None:
        if self.motor is not None:
            self.note(f"{_name(mount)}: a second motor mount; Apogee flies one motor")
            return
        motors = mm.findall("motor")
        if not motors:
            self.note(f"{_name(mount)} has no motor chosen; add `motor:` before you fly")
            return
        chosen = next((m for m in motors if m.get("configid") == self.default_config), motors[0])
        maker = _text(chosen, "manufacturer")
        designation = _text(chosen, "designation")
        overhang = _num(mm, "overhang", 0.0)
        beside = [self.base_dir] if self.base_dir is not None and self.base_dir.is_dir() else []
        catalog = MotorCatalog.load(beside)
        entry = None
        for query in (f"{maker} {designation}", designation):
            try:
                entry = catalog.get(query)
                break
            except MotorNotFoundError:
                continue
        if entry is None:
            self.note(
                f"motor {maker} {designation} is not in Apogee's catalogue: save its .eng "
                "or .rse thrust curve (thrustcurve.org has most motors) next to the .ork "
                "and import again, or add `motor: {file: <the curve>}`"
            )
            return
        if entry.bundled or self.base_dir is None:
            self.motor = {"name": entry.name}
        else:
            self.motor = {"file": entry.path.name, "designation": entry.motor.designation}
        if overhang:
            self.motor["overhang"] = _mm(overhang)
        if len(motors) > 1:
            self.note(
                f"the design has {len(motors)} motor configurations; imported the default, "
                f"{entry.name}"
            )

    # -- whole-assembly mass overrides ---------------------------------------------

    def _settle_groups(self, design: dict[str, Any]) -> None:
        if not self.groups:
            return
        try:
            rocket = rocket_from_dict(design, self.base_dir)
        except RocketFileError:
            return  # the caller's build reports the real problem
        # rocket.parts follow the YAML: nose, then each tube followed by its contents
        order: list[int] = []
        for item in design["components"]:
            ((_, spec),) = item.items()
            order.append(id(spec))
            for child in spec.get("contents", []) or []:
                ((_, cspec),) = child.items()
                order.append(id(cspec))
        props = {key: p.mass_properties() for key, p in zip(order, rocket.parts, strict=False)}
        for g in self.groups:
            keys = {self.spec_of[id(e)] for e in g.element.iter() if id(e) in self.spec_of}
            inside = [props[k] for k in keys if k in props]
            if not inside:
                continue
            mass = sum(p.mass for p in inside)
            cg = sum(p.mass * p.cg for p in inside) / mass if mass > 0 else 0.0
            delta = g.mass - mass
            if abs(delta) < 1e-4:
                continue
            if delta < 0:
                self.note(
                    f"{g.name} is overridden to {g.mass * 1000:.0f} g, lighter than its parts "
                    f"({mass * 1000:.0f} g); Apogee keeps the parts' own masses"
                )
                continue
            tube = next((t for t in self.tubes if t.x <= cg <= t.x + t.length), self.tubes[-1])
            ballast = {
                "mass": {
                    "name": f"Mass override, {g.name}",
                    "mass": _g(delta),
                    "position": _mm(min(max(cg - tube.x, 0.0), tube.length)),
                }
            }
            tube.entry.setdefault("contents", []).append(ballast)
            self.note(
                f"{g.name} is overridden to {g.mass * 1000:.0f} g; the {delta * 1000:.0f} g "
                "beyond its parts is added as ballast at its centre of gravity"
            )


def _freeform(el: Element) -> tuple[float, float, float, float]:
    """Root chord, span, area and tip leading-edge sweep of a freeform fin outline."""
    pts = [(float(p.get("x", "0")), float(p.get("y", "0"))) for p in el.iter("point")]
    if len(pts) < 3:
        raise OrkFileError(f"{_name(el)!r}: freeform fin with fewer than 3 points")
    xs = [x for x, _ in pts]
    root = max(xs) - min(xs)
    span = max(y for _, y in pts)
    area = 0.5 * abs(
        sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1], strict=True))
    )
    top = max(pts, key=lambda p: (p[1], -p[0]))
    return root, span, area, top[0] - min(xs)
