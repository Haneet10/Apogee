import numpy as np
import pytest

from apogee.earth import EARTH_RADIUS, G0, geometric_altitude, geopotential_altitude, gravity


def test_gravity_at_sea_level_is_g0():
    assert gravity(0.0) == G0


def test_gravity_inverse_square():
    assert gravity(EARTH_RADIUS) == pytest.approx(G0 / 4)


def test_geopotential_round_trip():
    z = np.linspace(-5_000.0, 86_000.0, 50)
    np.testing.assert_allclose(
        geometric_altitude(geopotential_altitude(z)), z, rtol=1e-12, atol=1e-9
    )


def test_geopotential_known_value():
    # 11 km geometric is 10,981 m geopotential (USSA 1976 Table I).
    assert geopotential_altitude(11_000.0) == pytest.approx(10_981.0, abs=0.5)


@pytest.mark.parametrize(
    ("geopotential", "geometric"),
    # USSA 1976 layer bases quoted in both altitudes (Table 4).
    [(20_000.0, 20_063.1), (32_000.0, 32_161.9), (47_000.0, 47_350.1)],
)
def test_geometric_altitude_matches_layer_bases(geopotential, geometric):
    assert geometric_altitude(geopotential) == pytest.approx(geometric, abs=0.1)


def test_array_input_keeps_shape_and_scalar_stays_float():
    z = np.array([[0.0, 1_000.0], [10_000.0, 30_000.0]])
    for fn in (gravity, geopotential_altitude, geometric_altitude):
        out = fn(z)
        assert isinstance(out, np.ndarray)
        assert out.shape == z.shape
        assert isinstance(fn(1_000.0), float)
    # Gravity falls monotonically with altitude.
    assert np.all(np.diff(gravity(z.ravel())) < 0)
