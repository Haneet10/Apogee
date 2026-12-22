r"""A searchable catalogue of motors: the bundled set plus your own ``.eng`` / ``.rse`` folders.

Every motor in the catalogue is a RASP or RockSim thrust curve (see :mod:`apogee.motor`).
The bundled set lives in ``apogee/data/motors`` (provenance in its README);
directories named in ``APOGEE_MOTOR_PATH`` or passed as ``extra_dirs`` are
read too, and a later folder's motor replaces a bundled one of the same name.

Motors are found by the name people use for them: the impulse letter and
average thrust (``M1670``), optionally with the propellant suffix (``K1000T``)
and the maker (``Cesaroni M1670``, ``CTI M1670``, ``AeroTech L2200G``)::

    >>> from apogee.motors import MotorCatalog
    >>> catalog = MotorCatalog.load()
    >>> catalog.get("cesaroni m1670").motor.designation
    'M1670-BS'
    >>> [e.name for e in catalog.search(impulse_class="L")]
    ['Cesaroni L851', 'AeroTech L2200G']

Reference: designation conventions from NAR Standards & Testing, "Motor
Designation" (impulse letter, average thrust in newtons, then delay).
"""

from __future__ import annotations

import difflib
import os
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from apogee.motor import MOTOR_SUFFIXES, Motor, MotorFileError, load_motor, parse_motors

__all__ = [
    "BUNDLED_DIR",
    "CatalogEntry",
    "MotorCatalog",
    "MotorNotFoundError",
    "common_name",
    "maker_name",
]

BUNDLED_DIR = Path(__file__).parent / "data" / "motors"

# Manufacturer codes used in .eng headers, mapped to the names people search for.
_MAKERS: dict[str, tuple[str, ...]] = {
    "CTI": ("Cesaroni", "CTI", "Cesaroni Technology"),
    "AT": ("AeroTech", "AT", "Aerotech"),
    "AMW": ("Animal Motor Works", "AMW", "Animal"),
    "LOKI": ("Loki Research", "Loki"),
    "HT": ("Hypertek", "HT"),
    "KBA": ("Kosdon by AeroTech", "KBA"),
    "EST": ("Estes", "EST"),
}

_NAME_RE = re.compile(r"(?<![A-Z0-9])(1/[248]A|[A-Z])(\d{1,5})([A-Z]{0,3})(?![A-Z0-9])")
_KEY_RE = re.compile(r"[^a-z0-9/]+")


class MotorNotFoundError(LookupError):
    """No motor in the catalogue matches; the message suggests close names."""


def maker_name(code: str) -> str:
    """The manufacturer's usual name for an ``.eng`` code (``"CTI"`` → ``"Cesaroni"``).

    >>> maker_name("AT"), maker_name("AMW/ProX"), maker_name("Acme")
    ('AeroTech', 'Animal Motor Works', 'Acme')
    """
    head = code.split("/")[0].strip().upper()
    names = _MAKERS.get(head)
    return names[0] if names else code.strip()


def common_name(designation: str) -> str:
    """The short name of a motor: impulse letter, average thrust and propellant.

    ``.eng`` designations carry extra parts (total impulse, propellant colour,
    delay); this keeps the part people say out loud.

    >>> common_name("1281-K360-WH-13A"), common_name("K1000T-P"), common_name("M1520-BS")
    ('K360', 'K1000T', 'M1520')
    >>> common_name("9977-M2245-IM-P"), common_name("L2200G")
    ('M2245', 'L2200G')
    """
    text = designation.upper()
    for match in _NAME_RE.finditer(text):
        letter, thrust, suffix = match.groups()
        if letter == "P" and not suffix:  # "P" alone means a plugged delay
            continue
        return f"{letter}{thrust}{suffix}"
    return designation.split("-")[0].upper()


def _key(text: str) -> str:
    return _KEY_RE.sub("", text.lower())


@dataclass(frozen=True)
class CatalogEntry:
    """One motor in the catalogue.

    Attributes:
        motor: The thrust curve and its mass data.
        path: The ``.eng`` or ``.rse`` file it came from.
        bundled: ``True`` for motors shipped with Apogee.
    """

    motor: Motor
    path: Path
    bundled: bool = True

    @property
    def maker(self) -> str:
        """Manufacturer name, e.g. ``"Cesaroni"``."""
        return maker_name(self.motor.manufacturer)

    @property
    def short_name(self) -> str:
        """Impulse letter, average thrust and propellant, e.g. ``"M1670"``."""
        return common_name(self.motor.designation)

    @property
    def name(self) -> str:
        """Maker and short name, e.g. ``"Cesaroni M1670"``; unique in a catalogue."""
        return f"{self.maker} {self.short_name}"

    @property
    def keys(self) -> tuple[str, ...]:
        """Normalised strings a query is matched against."""
        names = {self.short_name, self.motor.designation, self.path.stem}
        out = {_key(n) for n in names}
        out |= {_key(f"{mk} {n}") for mk in self._maker_names() for n in names}
        return tuple(sorted(out))

    def matches(self, query: str) -> bool:
        """``True`` if every word of ``query`` appears in the motor's names.

        >>> e = MotorCatalog.load().get("M1670")
        >>> e.matches("cesaroni m1670"), e.matches("cti m16"), e.matches("aerotech")
        (True, True, False)
        """
        words = [_key(w) for w in query.split() if _key(w)]
        haystack = " ".join(self.keys) + " " + " ".join(_key(n) for n in self._maker_names())
        return all(w in haystack for w in words)

    def _maker_names(self) -> tuple[str, ...]:
        head = self.motor.manufacturer.split("/")[0].strip().upper()
        return _MAKERS.get(head, (self.motor.manufacturer,))


def motor_path_dirs(env: str | None = None) -> list[Path]:
    """Directories listed in ``APOGEE_MOTOR_PATH`` (``os.pathsep``-separated)."""
    raw = os.environ.get("APOGEE_MOTOR_PATH", "") if env is None else env
    return [Path(p).expanduser() for p in raw.split(os.pathsep) if p.strip()]


@dataclass(frozen=True)
class MotorCatalog:
    """Motors available to :func:`apogee.motors.MotorCatalog.get` and ``apogee pick``.

    Attributes:
        entries: Every motor, sorted by impulse.
        warnings: Files that could not be read (the rest still loaded).
    """

    entries: tuple[CatalogEntry, ...]
    warnings: tuple[str, ...] = ()

    @classmethod
    def load(cls, extra_dirs: Iterable[str | Path] = (), *, use_env: bool = True) -> MotorCatalog:
        """Read the bundled motors, then ``APOGEE_MOTOR_PATH``, then ``extra_dirs``.

        Raises:
            NotADirectoryError: If an extra directory does not exist.
        """
        by_name: dict[str, CatalogEntry] = {}
        warnings: list[str] = []
        sources: list[tuple[Path, bool]] = [(BUNDLED_DIR, True)]
        if use_env:
            sources += [(d, False) for d in motor_path_dirs()]
        for d in extra_dirs:
            path = Path(d).expanduser()
            if not path.is_dir():
                raise NotADirectoryError(f"motor folder not found: {path}")
            sources.append((path, False))
        for directory, bundled in sources:
            if not directory.is_dir():
                warnings.append(f"APOGEE_MOTOR_PATH folder not found: {directory}")
                continue
            files = (
                f for f in directory.iterdir() if f.suffix.lower() in MOTOR_SUFFIXES and f.is_file()
            )
            for file in sorted(files):
                try:
                    motors = parse_motors(
                        file.read_text(encoding="utf-8", errors="replace"), file.name
                    )
                except MotorFileError as exc:
                    warnings.append(f"{file.name}: {exc}")
                    continue
                for motor in motors:
                    entry = CatalogEntry(motor, file, bundled)
                    by_name[entry.name.upper()] = entry
        entries = sorted(by_name.values(), key=lambda e: (e.motor.total_impulse, e.name))
        return cls(tuple(entries), tuple(warnings))

    def __len__(self) -> int:
        return len(self.entries)

    def __iter__(self) -> Iterator[CatalogEntry]:
        """Iterate over the entries, smallest impulse first."""
        return iter(self.entries)

    def search(
        self,
        query: str = "",
        *,
        impulse_class: str | Sequence[str] | None = None,
        diameter: float | None = None,
        maker: str | None = None,
    ) -> list[CatalogEntry]:
        """Motors matching every filter given, smallest impulse first.

        Args:
            query: Words that must all appear in the motor's names.
            impulse_class: A letter such as ``"L"``, or several.
            diameter: Casing diameter [m], matched within 1 mm.
            maker: Manufacturer name or code (``"Cesaroni"``, ``"CTI"``).
        """
        classes = (
            None
            if impulse_class is None
            else {impulse_class.upper()}
            if isinstance(impulse_class, str)
            else {c.upper() for c in impulse_class}
        )
        out = []
        for e in self.entries:
            if query and not e.matches(query):
                continue
            if classes is not None and e.motor.impulse_class not in classes:
                continue
            if diameter is not None and abs(e.motor.diameter - diameter) > 1e-3:
                continue
            if maker is not None and _key(maker) not in {_key(n) for n in e._maker_names()}:
                continue
            out.append(e)
        return out

    def get(self, name: str) -> CatalogEntry:
        """The one motor called ``name`` (``"M1670"``, ``"CTI M1670"``, a file stem).

        An exact match on a short name, full name, designation or file name
        wins; otherwise the words of ``name`` must pick out a single motor.

        Raises:
            MotorNotFoundError: If nothing matches, or several motors do; the
                message lists them or suggests close names.
        """
        wanted = _key(name)
        exact = [e for e in self.entries if wanted in e.keys]
        if len(exact) == 1:
            return exact[0]
        found = exact or self.search(name)
        if len(found) == 1:
            return found[0]
        if found:
            names = ", ".join(e.name for e in found)
            raise MotorNotFoundError(f"{name!r} matches several motors ({names}); name one")
        close = difflib.get_close_matches(
            name.upper(), [e.short_name for e in self.entries], n=3, cutoff=0.5
        )
        hint = f"; did you mean {' or '.join(close)}?" if close else ""
        raise MotorNotFoundError(
            f"no motor called {name!r} in the catalogue ({len(self)} motors){hint} "
            "Run `apogee motors` to list them, or add your own with APOGEE_MOTOR_PATH."
        )


def resolve_motor(spec: str, catalog: MotorCatalog | None = None) -> tuple[Motor, str]:
    """A motor from a file path or a catalogue name, and a label saying which.

    ``spec`` is read as a path when it names an existing file or ends in
    ``.eng`` or ``.rse``; otherwise it is looked up in ``catalog`` (default:
    the bundled catalogue plus ``APOGEE_MOTOR_PATH``).

    Raises:
        FileNotFoundError, MotorFileError, MotorNotFoundError: With a message
        saying what to fix.
    """
    path = Path(spec).expanduser()
    if path.is_file() or spec.lower().endswith(MOTOR_SUFFIXES):
        return load_motor(path), str(path)
    entry = (catalog or MotorCatalog.load()).get(spec)
    return entry.motor, f"catalogue: {entry.path.name}"
