import re

import pytest

from apogee.motor import parse_eng
from apogee.motors import (
    BUNDLED_DIR,
    MotorCatalog,
    MotorNotFoundError,
    common_name,
    maker_name,
    motor_path_dirs,
    resolve_motor,
)


@pytest.fixture(scope="module")
def catalog():
    return MotorCatalog.load(use_env=False)


@pytest.mark.parametrize(
    ("designation", "short"),
    [
        ("M1670-BS", "M1670"),
        ("1281-K360-WH-13A", "K360"),
        ("K1000T-P", "K1000T"),
        ("9977-M2245-IM-P", "M2245"),
        ("K828FJ", "K828FJ"),
        ("3683-L851-WH-P", "L851"),
        ("1/2A6-2", "1/2A6"),
        ("C6-5", "C6"),
    ],
)
def test_common_name(designation, short):
    assert common_name(designation) == short


def test_maker_names():
    assert maker_name("CTI") == "Cesaroni"
    assert maker_name("AT") == "AeroTech"
    assert maker_name("AMW/ProX") == "Animal Motor Works"


def test_bundled_catalogue_loads_cleanly(catalog):
    assert len(catalog) == len(list(BUNDLED_DIR.glob("*.eng"))) == 16
    assert catalog.warnings == ()
    impulses = [e.motor.total_impulse for e in catalog]
    assert impulses == sorted(impulses)
    names = [e.name for e in catalog]
    assert len(set(names)) == len(names)


# Cesaroni and AMW file names carry the certified total impulse in N·s
# (e.g. Cesaroni_1281K360-13A). The thrust curves must integrate to it.
@pytest.mark.parametrize("path", sorted(BUNDLED_DIR.glob("*.eng")), ids=lambda p: p.stem)
def test_curves_match_the_certified_numbers_in_their_names(path):
    (motor,) = parse_eng(path.read_text())
    match = re.search(r"_(\d{4,5})([K-N])(\d+)", path.stem)
    if match:
        certified = float(match.group(1))
        assert motor.total_impulse == pytest.approx(certified, rel=0.01)
    # The impulse letter in the name agrees with the curve (M1939W is the
    # documented exception: it integrates just past the M limit).
    if path.stem != "AeroTech_M1939W":
        assert motor.impulse_check() is None


def test_get_by_short_name_full_name_and_file_stem(catalog):
    for query in ("M1670", "m1670", "Cesaroni M1670", "CTI M1670", "Cesaroni_M1670", "M1670-BS"):
        assert catalog.get(query).motor.designation == "M1670-BS"


def test_exact_short_name_beats_prefix(catalog):
    # Both AT K400C and CTI K400 contain "k400"; the exact short name wins.
    assert catalog.get("K400").maker == "Cesaroni"
    assert catalog.get("K400C").maker == "AeroTech"


def test_ambiguous_and_unknown_names_explain_themselves(catalog):
    with pytest.raises(MotorNotFoundError, match="several motors"):
        catalog.get("cesaroni k")
    with pytest.raises(MotorNotFoundError, match="did you mean M1670"):
        catalog.get("M1607")


def test_search_filters(catalog):
    assert [e.short_name for e in catalog.search(impulse_class="L")] == ["L851", "L2200G"]
    assert {e.motor.diameter for e in catalog.search(diameter=0.054)} == {0.054}
    assert all(e.maker == "AeroTech" for e in catalog.search(maker="AT"))
    assert [e.short_name for e in catalog.search("aerotech", impulse_class=["L", "M"])] == [
        "L2200G",
        "M650W",
    ]
    assert catalog.search("nothing-like-this") == []


def test_user_folders_add_and_override(tmp_path, monkeypatch):
    mine = tmp_path / "mine"
    mine.mkdir()
    (mine / "custom.eng").write_text("J99-P 38 300 P 0.5 1.0 Acme\n0.1 120\n5.0 100\n5.1 0\n")
    (mine / "broken.eng").write_text("this is not a motor\n")
    monkeypatch.setenv("APOGEE_MOTOR_PATH", str(mine))
    cat = MotorCatalog.load()
    assert len(cat) == 17
    assert cat.get("Acme J99").motor.manufacturer == "Acme"
    assert any("broken.eng" in w for w in cat.warnings)
    assert motor_path_dirs() == [mine]


def test_upper_case_eng_extension_is_read(tmp_path):
    (tmp_path / "LOUD.ENG").write_text("J99-P 38 300 P 0.5 1.0 Acme\n0.1 120\n5.0 100\n5.1 0\n")
    (tmp_path / "notes.txt").write_text("not a motor\n")
    cat = MotorCatalog.load([tmp_path], use_env=False)
    assert cat.get("Acme J99").path.name == "LOUD.ENG"
    assert cat.warnings == ()


def test_missing_extra_folder_is_an_error(tmp_path):
    with pytest.raises(NotADirectoryError, match="motor folder not found"):
        MotorCatalog.load([tmp_path / "nope"], use_env=False)


def test_resolve_motor_takes_paths_or_names(tmp_path):
    motor, label = resolve_motor("L2200G")
    assert motor.designation == "L2200G" and label.startswith("catalogue")
    path = tmp_path / "x.eng"
    path.write_text("C10 29 70 0 0.010 0.025 X\n0.1 10\n1.0 0\n")
    motor, label = resolve_motor(str(path))
    assert motor.designation == "C10" and label == str(path)
    with pytest.raises(FileNotFoundError):
        resolve_motor(str(tmp_path / "missing.eng"))
