"""Quaternion helpers: the identities the 6-DOF integrator relies on."""

import math

import numpy as np
import pytest

from apogee import rotation

RNG = np.random.default_rng(7)


def random_unit_quaternion() -> np.ndarray:
    q = RNG.normal(size=4)
    return q / np.linalg.norm(q)


@pytest.mark.parametrize("_", range(5))
def test_matrix_is_a_proper_rotation(_):
    r = rotation.to_matrix(random_unit_quaternion())
    np.testing.assert_allclose(r @ r.T, np.eye(3), atol=1e-12)
    assert math.isclose(np.linalg.det(r), 1.0, abs_tol=1e-12)


def test_rotate_inverse_undoes_rotate():
    q = random_unit_quaternion()
    v = np.array([0.3, -1.2, 4.0])
    np.testing.assert_allclose(rotation.rotate_inverse(q, rotation.rotate(q, v)), v, atol=1e-12)


def test_product_composes_rotations_q_first():
    p, q = random_unit_quaternion(), random_unit_quaternion()
    np.testing.assert_allclose(
        rotation.to_matrix(rotation.multiply(p, q)),
        rotation.to_matrix(p) @ rotation.to_matrix(q),
        atol=1e-12,
    )


def test_rate_keeps_the_quaternion_unit_length():
    # d|q|²/dt = 2 q·q̇ must vanish, or the attitude drifts off the unit sphere.
    q = random_unit_quaternion()
    qdot = rotation.rate(q, [0.4, -2.0, 15.0])
    assert abs(float(np.dot(q, qdot))) < 1e-12


def test_rate_about_one_axis_matches_axis_angle_derivative():
    omega, t, h = 3.0, 0.7, 1e-6
    q = rotation.from_axis_angle([0, 0, 1], omega * t)
    numeric = (
        rotation.from_axis_angle([0, 0, 1], omega * (t + h))
        - rotation.from_axis_angle([0, 0, 1], omega * (t - h))
    ) / (2 * h)
    np.testing.assert_allclose(rotation.rate(q, [0, 0, omega]), numeric, atol=1e-8)


def _unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=np.float64)
    return v / np.linalg.norm(v)


@pytest.mark.parametrize(
    "a, b",
    [
        ([0, 0, 1], [0, 0, 1]),  # already aligned
        ([0, 0, 1], [0, 0, -1]),  # opposite, perpendicular picked from x
        ([1, 0, 0], [-1, 0, 0]),  # opposite along x, perpendicular picked from y
        ([2, 1, 0], [0, -3, 5]),  # unnormalised inputs
    ],
)
def test_from_two_vectors_turns_a_onto_b(a, b):
    q = rotation.from_two_vectors(a, b)
    assert math.isclose(np.linalg.norm(q), 1.0, abs_tol=1e-12)
    np.testing.assert_allclose(rotation.rotate(q, _unit(a)), _unit(b), atol=1e-12)


@pytest.mark.parametrize(
    "axis, angle",
    [
        ([0, 0, 0], 1.0),
        ([0, 1], 1.0),
        ([0, math.inf, 0], 1.0),
        ([0, 0, 1], math.nan),
    ],
)
def test_from_axis_angle_rejects_bad_input(axis, angle):
    with pytest.raises(ValueError):
        rotation.from_axis_angle(axis, angle)


@pytest.mark.parametrize(
    "a, b", [([0, 0, 0], [1, 0, 0]), ([1, 0], [1, 0, 0]), ([math.nan, 0, 0], [1, 0, 0])]
)
def test_from_two_vectors_rejects_bad_input(a, b):
    with pytest.raises(ValueError):
        rotation.from_two_vectors(a, b)
