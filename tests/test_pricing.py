import numpy as np
import pytest

from aster.pricing import discrimination, spearman, summarise


def test_spearman_is_one_for_a_monotone_relationship():
    a = np.arange(10, dtype=float)
    assert spearman(a, a ** 3) == pytest.approx(1.0)
    assert spearman(a, -a ** 3) == pytest.approx(-1.0)


def test_spearman_refuses_degenerate_input_rather_than_returning_zero():
    # A constant signal has no ranking, so the answer is "unknown", not 0.0.
    assert spearman(np.ones(8), np.arange(8.0)) is None
    assert spearman(np.arange(2.0), np.arange(2.0)) is None


def test_discrimination_scores_a_perfect_signal_at_one_and_an_inverted_one_at_zero():
    error = np.array([0.1, 0.2, 2.0, 3.0])
    assert discrimination(error, error)["auroc_large_error"] == pytest.approx(1.0)
    assert discrimination(-error, error)["auroc_large_error"] == pytest.approx(0.0)


def test_discrimination_reports_no_auroc_when_every_error_is_on_one_side():
    # With no large errors there is nothing to detect, and 0.5 would be a lie.
    small = np.array([0.1, 0.2, 0.3])
    result = discrimination(small, small)
    assert result["auroc_large_error"] is None
    assert result["large_errors"] == 0
    assert result["evaluated"] == 3


def test_discrimination_counts_against_the_reliability_threshold():
    # Errors above 1.0 log units, the threshold reliability-v1 used, so the
    # AUROC numbers stay comparable with the 0.477 and 0.610 on record.
    error = np.array([0.5, 1.5, 0.9, 1.01])
    assert discrimination(np.arange(4.0), error)["large_errors"] == 2


def test_summarise_averages_within_a_size_and_skips_absent_values():
    rows = [
        {"size": 32, "ridge": {"normalised_mae": 1.0, "beats_mean_ratio": 0.9},
         "gp": {"beats_mean_ratio": 0.8}, "interval": {"half_width": 2.0,
                                                       "mean_predictor_half_width": 2.2},
         "discrimination": {"bootstrap_disagreement": {"auroc_large_error": 0.5},
                            "chemical_novelty": {"auroc_large_error": 0.6},
                            "tanimoto_gp_spread": {"auroc_large_error": 0.7}}},
        {"size": 32, "ridge": {"normalised_mae": 2.0, "beats_mean_ratio": 0.7},
         "gp": {"beats_mean_ratio": 0.6}, "interval": {"half_width": 3.0,
                                                       "mean_predictor_half_width": None},
         "discrimination": {"bootstrap_disagreement": {"auroc_large_error": None},
                            "chemical_novelty": {"auroc_large_error": 0.8},
                            "tanimoto_gp_spread": {"auroc_large_error": 0.9}}},
        {"size": 64, "skipped": "insufficient rows at this size"},
    ]
    summary = summarise(rows)
    assert [s["size"] for s in summary] == [32]
    at = summary[0]
    assert at["cases"] == 2
    assert at["normalised_mae"] == pytest.approx(1.5)
    assert at["beats_mean_ratio"] == pytest.approx(0.8)
    # One of the two had no no-chemistry width, so the mean is over the other.
    assert at["mean_predictor_half_width"] == pytest.approx(2.2)
    # One bootstrap AUROC was undefined and is left out rather than counted as 0.5.
    assert at["auroc_bootstrap"] == pytest.approx(0.5)
    assert at["auroc_novelty"] == pytest.approx(0.7)
