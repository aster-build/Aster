"""A Gaussian process over Morgan fingerprints, with a Tanimoto kernel.

Why this exists, in Aster's own numbers rather than the literature's. The
reliability study asked whether the model can tell when it is about to be wrong.
Bootstrap disagreement — refitting ridge on 16 resamples and taking the spread —
ranked errors above 1 pKi at **AUROC 0.477**, worse than chance, with correlation
-0.034 against the actual error. In the same 252 replays, plain Tanimoto distance
to the nearest already-measured compound scored **AUROC 0.610** and correlation
0.204. Weak, but clearly the better of the two.

A Gaussian process with a Tanimoto kernel produces an uncertainty that *is* a
function of Tanimoto distance to the measured set, by construction: far from
everything it has seen, the posterior variance rises toward the prior. So this
fits the quantity Aster already measured to be the more informative one, instead
of the quantity it measured to be useless.

What to expect, stated before any run. This should order risk better than
bootstrap disagreement. It should **not** make intervals narrower:
`docs/CONFORMAL.md` found a 90% split-conformal half-width of 1.77 pKi against
1.81 for the same recipe wrapped round a model with no chemistry in it, and width
at forty measurements is bounded by how little data there is, not by the method.
A narrower interval here would be a reason for suspicion, not celebration.

This module adds a model family. It does not change any production pick: nothing
in `campaign.propose()` calls it.
"""
from __future__ import annotations

import numpy as np
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import Hyperparameter, Kernel, WhiteKernel

# Jitter added to the diagonal so a kernel matrix that is positive definite in
# exact arithmetic still factorises in float64. This is numerical, not a noise
# model; the noise model is the WhiteKernel term below.
JITTER = 1e-8


def tanimoto_similarity(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Pairwise Tanimoto similarity between two sets of binary fingerprints.

    For binary vectors the Tanimoto (Jaccard) coefficient is
    ``|a and b| / |a or b| = a.b / (|a| + |b| - a.b)``, and it is a positive
    definite kernel, which is what makes it usable in a Gaussian process. That
    result holds for binary vectors; it does not hold in general for count
    fingerprints, so this function rejects anything that is not 0/1.

    uint8 dot products overflow above 255 shared bits, the bug
    `aster.acquisition.tanimoto` corrects by working in float32. Here the
    products are taken in **float64** instead, for two reasons: float64 is exact
    for integers well beyond 2048 so the bit counts carry no rounding at all,
    and a float32 kernel matrix is poorly conditioned for the Cholesky
    factorisation a Gaussian process performs on it. The matrices are at most a
    few hundred rows square, so the extra memory is irrelevant.
    """
    a = np.asarray(a)
    b = np.asarray(b)
    if a.ndim != 2 or b.ndim != 2 or a.shape[1] != b.shape[1]:
        raise ValueError("Fingerprints must be two-dimensional with matching width")
    if not (np.isin(a, (0, 1)).all() and np.isin(b, (0, 1)).all()):
        raise ValueError("Tanimoto kernel requires binary fingerprints; counts are "
                         "not positive definite under this coefficient")
    x = a.astype(np.float64)
    y = b.astype(np.float64)
    intersection = x @ y.T
    union = x.sum(axis=1)[:, None] + y.sum(axis=1)[None, :] - intersection
    # Two all-zero fingerprints share every bit they have, which is none. Aster
    # already treats that degenerate pair as similarity 1 in acquisition.py;
    # keeping the convention identical avoids two definitions of "similar".
    return np.divide(intersection, union, out=np.ones_like(intersection), where=union > 0)


class Tanimoto(Kernel):
    """``variance * tanimoto(x, y)``, with the variance fitted by the GP.

    One hyperparameter only. The Tanimoto coefficient has no length scale to
    tune: the fingerprint recipe fixes the geometry, which is the point of using
    a fixed representation at this data size.
    """

    def __init__(self, variance: float = 1.0,
                 variance_bounds: tuple[float, float] = (1e-3, 1e3)):
        self.variance = variance
        self.variance_bounds = variance_bounds

    @property
    def hyperparameter_variance(self) -> Hyperparameter:
        return Hyperparameter("variance", "numeric", self.variance_bounds)

    def __call__(self, X, Y=None, eval_gradient=False):
        similarity = tanimoto_similarity(X, X if Y is None else Y)
        kernel = self.variance * similarity
        if not eval_gradient:
            return kernel
        if Y is not None:
            raise ValueError("Gradient is only defined for the symmetric case")
        # K = v * T, so dK/d(log v) = v * T = K.
        return kernel, kernel[:, :, np.newaxis]

    def diag(self, X):
        # Tanimoto(x, x) is 1 for any fingerprint, including the all-zero one
        # under the convention above.
        return np.full(len(X), float(self.variance))

    def is_stationary(self) -> bool:
        return False

    def __repr__(self) -> str:
        return f"Tanimoto(variance={self.variance:.3g})"


class TanimotoGP:
    """Fit/predict in the shape the reliability and bracket harnesses already use.

    ``predict`` returns ``(mean, standard_deviation)``, matching
    `aster.acquisition.ReliabilityModel`, so this drops into the same arms
    without a new interface.

    The standard deviation is the posterior spread of the latent function. It
    excludes the fitted observation noise, because the question being asked is
    "how much does the model not know about this compound", not "how noisy will
    the assay be". The fitted noise is recorded separately in ``noise_`` so the
    two are never silently added together.
    """

    def __init__(self, seed: int = 0, variance_bounds: tuple[float, float] = (1e-3, 1e3),
                 noise_bounds: tuple[float, float] = (1e-5, 1e1), restarts: int = 2):
        self.seed = seed
        self.variance_bounds = variance_bounds
        self.noise_bounds = noise_bounds
        self.restarts = restarts

    def fit(self, x, y):
        x = np.asarray(x)
        y = np.asarray(y, dtype=np.float64)
        if len(x) != len(y):
            raise ValueError("Mismatched features and targets")
        if len(y) < 2:
            raise ValueError("A Gaussian process needs at least two measurements")
        kernel = (Tanimoto(variance=float(np.var(y)) or 1.0,
                           variance_bounds=self.variance_bounds)
                  + WhiteKernel(noise_level=max(float(np.var(y)) * 0.1, self.noise_bounds[0]),
                                noise_level_bounds=self.noise_bounds))
        self.model_ = GaussianProcessRegressor(
            kernel=kernel, alpha=JITTER, normalize_y=True,
            n_restarts_optimizer=self.restarts, random_state=self.seed).fit(x, y)
        self.noise_ = float(self.model_.kernel_.k2.noise_level)
        self.signal_variance_ = float(self.model_.kernel_.k1.variance)
        self.log_marginal_likelihood_ = float(self.model_.log_marginal_likelihood_value_)
        self.n_observed_ = len(y)
        return self

    def predict(self, x):
        mean, spread = self.model_.predict(np.asarray(x), return_std=True)
        if not np.isfinite(mean).all() or not np.isfinite(spread).all():
            raise ValueError("Nonfinite predictions")
        return mean, spread

    def report(self) -> dict:
        """What the fit decided, for the decision record."""
        return {
            "family": "tanimoto_gp",
            "kernel": "variance * Tanimoto(binary Morgan) + WhiteKernel",
            "signal_variance": self.signal_variance_,
            "fitted_noise": self.noise_,
            "log_marginal_likelihood": self.log_marginal_likelihood_,
            "observations": self.n_observed_,
            "uncertainty_is": "posterior spread of the latent function, excluding "
                              "the fitted observation noise",
            "not_a_calibrated_interval": "This is a model-internal spread. It is not "
                                         "a conformal interval and carries no coverage "
                                         "guarantee; use aster.conformal for that.",
        }
