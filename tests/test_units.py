import numpy as np
import pytest

from apogee.units import UnitError, parse_density, parse_length, parse_mass


@pytest.mark.parametrize(
    ("value", "metres"),
    [(0.5, 0.5), (2, 2.0), ("102mm", 0.102), ("4 in", 0.1016), ("1.5ft", 0.4572), ("3 cm", 0.03)],
)
def test_lengths(value, metres):
    assert parse_length(value) == pytest.approx(metres)


@pytest.mark.parametrize(
    ("value", "kg"),
    [("450g", 0.45), ("1.2 oz", 0.0340194), ("2lb", 0.90718474), (1.5, 1.5), ("1,250 g", 1.25)],
)
def test_masses(value, kg):
    assert parse_mass(value) == pytest.approx(kg)


def test_density_units():
    assert parse_density("1.85 g/cm3") == pytest.approx(1850.0)
    assert parse_density(630) == 630.0


@pytest.mark.parametrize(
    ("value", "si"),
    [("2 lbs", 0.90718474), ("1200 kg/m^3", 1200.0), ("1.85 g/cm^3", 1850.0), ("0.95 g/cc", 950.0)],
)
def test_common_alternate_spellings(value, si):
    parse = parse_mass if "lb" in value else parse_density
    assert parse(value) == pytest.approx(si)


@pytest.mark.parametrize(
    ("value", "si"),
    [
        ("3 inches", 0.0762),
        ("1 inch", 0.0254),
        ("2 feet", 0.6096),
        ("1 foot", 0.3048),
        ("1.5 metres", 1.5),
        ("2 meters", 2.0),
        ("12 centimetres", 0.12),
        ("98 millimeters", 0.098),
    ],
)
def test_spelled_out_lengths(value, si):
    assert parse_length(value) == pytest.approx(si)


@pytest.mark.parametrize(
    ("value", "si"),
    [
        ("250 grams", 0.25),
        ("1 pound", 0.45359237),
        ("4 ounces", 0.1133980925),
        ("1.2 kilograms", 1.2),
    ],
)
def test_spelled_out_masses(value, si):
    assert parse_mass(value) == pytest.approx(si)


def test_aliases_do_not_cross_kinds():
    with pytest.raises(UnitError, match="unknown length unit"):
        parse_length("2 lbs")
    with pytest.raises(UnitError, match="unknown mass unit"):
        parse_mass("3 inches")


def test_unknown_unit_lists_the_accepted_ones():
    with pytest.raises(UnitError, match=r"use one of: m, cm, mm, in, ft"):
        parse_length("3 furlongs")


def test_mass_unit_on_a_length_is_rejected():
    with pytest.raises(UnitError, match="unknown length unit"):
        parse_length("40g")


@pytest.mark.parametrize("bad", ["", "long", True, None, [1]])
def test_non_numbers_are_rejected(bad):
    with pytest.raises(UnitError):
        parse_length(bad)


def test_zero_and_negative():
    with pytest.raises(UnitError, match="more than zero"):
        parse_length(0)
    assert parse_length("0mm", allow_zero=True) == 0.0
    with pytest.raises(UnitError, match="zero or more"):
        parse_length("-1mm", allow_zero=True)


@pytest.mark.parametrize("value", [np.float32(0.25), np.float64(0.25), np.int64(2)])
def test_numpy_scalars_are_read_as_si(value):
    assert parse_length(value) == pytest.approx(float(value))


@pytest.mark.parametrize("value", [float("inf"), float("nan"), "1e400 mm"])
def test_non_finite_values_are_rejected(value):
    # YAML reads `.inf` and `.nan` as floats, and a huge exponent overflows.
    with pytest.raises(UnitError, match="finite"):
        parse_length(value)


@pytest.mark.parametrize("value", ["1,5 m", "0,25m", "12,50 mm", "1,2,3 m", ",5 m"])
def test_decimal_commas_are_rejected_not_misread(value):
    # Stripping the comma would turn "1,5 m" into 15 m without a word.
    with pytest.raises(UnitError, match="commas only separate thousands"):
        parse_length(value)


@pytest.mark.parametrize(("value", "metres"), [("1,250 mm", 1.25), ("12,000.5mm", 12.0005)])
def test_thousands_separators_still_work(value, metres):
    assert parse_length(value) == pytest.approx(metres)
