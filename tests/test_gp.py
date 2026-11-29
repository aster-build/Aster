import numpy as np
import pytest

from aster.acquisition import tanimoto
from aster.gp import Tanimoto, TanimotoGP, tanimoto_similarity


def binary(rows, width=256, density=0.1, seed=0):
    rng = np.random.default_rng(seed)
    return (rng.random((rows, width)) < density).astype(np.uint8)


def test_similarity_matches_hand_computed_values():
    a = np.array([[1, 1, 0, 0], [1, 0, 1, 0]], dtype=np.uint8)
    # Row pair shares one bit of three present in either: 1/3.
    np.testing.assert_allclose(tanimoto_similarity(a, a), [[1, 1 / 3], [1 / 3, 1]])


def test_similarity_agrees_with_the_existing_acquisition_implementation():
    # Two definitions of "similar" in one codebase would be a bug, so this pins
    # the new kernel to aster.acquisition.tanimoto on binary input.
    x = binary(12, seed=3)
    np.testing.assert_allclose(tanimoto_similarity(x, x), tanimoto(x, x), atol=1e-6)


def test_similarity_does_not_overflow_above_255_shared_bits():
    x = np.ones((2, 2048), dtype=np.uint8)
    x[1, :1024] = 0
    np.testing.assert_allclose(tanimoto_similarity(x, x), [[1, 0.5], [0.5, 1]])


def test_all_zero_fingerprints_follow_the_existing_convention():
    np.testing.assert_array_equal(tanimoto_similarity(np.zeros((1, 4)), np.zeros((1, 4))), [[1]])


def test_count_fingerprints_are_rejected_rather_than_silently_accepted():
    counts = np.array([[2, 0, 1, 0]], dtype=np.uint8)
    with pytest.raises(ValueError, match="binary"):
        tanimoto_similarity(counts, counts)


def test_mismatched_widths_are_rejected():
    with pytest.raises(ValueError, match="matching width"):
        tanimoto_similarity(binary(2, width=8), binary(2, width=16))


def test_kernel_matrix_is_positive_semidefinite():
    # The property that makes Tanimoto usable in a Gaussian process at all.
    kernel = Tanimoto(variance=2.0)
    matrix = kernel(binary(40, seed=7))
    eigenvalues = np.linalg.eigvalsh(matrix)
    assert eigenvalues.min() > -1e-8, eigenvalues.min()


def test_kernel_diagonal_is_the_variance():
    kernel = Tanimoto(variance=3.5)
    x = binary(6, seed=11)
    np.testing.assert_allclose(kernel.diag(x), np.full(6, 3.5))
    np.testing.assert_allclose(np.diag(kernel(x)), np.full(6, 3.5))


def test_kernel_gradient_matches_a_numeric_derivative():
    x = binary(8, seed=5)
    kernel = Tanimoto(variance=1.7)
    _, gradient = kernel(x, eval_gradient=True)
    step = 1e-6
    # The hyperparameter is log(variance), so perturb in log space.
    low = Tanimoto(variance=float(np.exp(np.log(1.7) - step)))(x)
    high = Tanimoto(variance=float(np.exp(np.log(1.7) + step)))(x)
    np.testing.assert_allclose(gradient[:, :, 0], (high - low) / (2 * step), rtol=1e-4)


def test_kernel_gradient_is_refused_for_the_cross_covariance():
    x, y = binary(4, seed=1), binary(3, seed=2)
    with pytest.raises(ValueError, match="symmetric"):
        Tanimoto()(x, y, eval_gradient=True)


def test_uncertainty_rises_with_distance_from_the_measured_set():
    """The load-bearing claim of the module.

    Bootstrap disagreement scored AUROC 0.477 on this question; chemical novelty
    scored 0.610. A Tanimoto GP's spread should track novelty by construction,
    so a compound sharing no bits with anything measured must come back less
    certain than one inside the measured cluster.
    """
    width = 256
    rng = np.random.default_rng(0)
    # A tight cluster: every training compound shares the first 40 bits.
    train = np.zeros((24, width), dtype=np.uint8)
    train[:, :40] = 1
    for row in train:
        row[rng.choice(np.arange(40, 128), 6, replace=False)] = 1
    y = rng.normal(7.0, 0.4, len(train))

    near = train[0].copy()
    near[200] = 1
    far = np.zeros(width, dtype=np.uint8)
    far[180:220] = 1

    model = TanimotoGP(seed=0).fit(train, y)
    _, spread = model.predict(np.vstack([near, far]))
    assert spread[1] > spread[0], (spread[0], spread[1])


def test_prediction_far_from_the_data_reverts_toward_the_training_mean():
    width = 128
    train = np.zeros((16, width), dtype=np.uint8)
    train[:, :20] = 1
    for index, row in enumerate(train):
        row[20 + index] = 1
    y = np.full(16, 8.0)
    far = np.zeros((1, width), dtype=np.uint8)
    far[0, 100:120] = 1
    mean, _ = TanimotoGP(seed=0).fit(train, y).predict(far)
    assert abs(mean[0] - 8.0) < 1.0


def test_fit_is_reproducible_and_reports_what_it_decided():
    x, y = binary(20, seed=9), np.random.default_rng(9).normal(6, 1, 20)
    first = TanimotoGP(seed=4).fit(x, y)
    second = TanimotoGP(seed=4).fit(x, y)
    np.testing.assert_allclose(first.predict(x)[0], second.predict(x)[0])
    report = first.report()
    assert report["family"] == "tanimoto_gp"
    assert report["observations"] == 20
    assert report["fitted_noise"] > 0
    assert "not a conformal interval" in report["not_a_calibrated_interval"].lower()


def test_predict_returns_finite_mean_and_nonnegative_spread():
    x, y = binary(18, seed=2), np.random.default_rng(2).normal(5, 1.5, 18)
    mean, spread = TanimotoGP(seed=0).fit(x, y).predict(binary(7, seed=21))
    assert mean.shape == (7,) and spread.shape == (7,)
    assert np.isfinite(mean).all() and (spread >= 0).all()


def test_too_few_measurements_and_mismatched_lengths_are_refused():
    with pytest.raises(ValueError, match="at least two"):
        TanimotoGP().fit(binary(1), np.array([1.0]))
    with pytest.raises(ValueError, match="Mismatched"):
        TanimotoGP().fit(binary(4), np.array([1.0, 2.0]))
