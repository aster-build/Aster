import numpy as np
import pytest

from aster.descriptors import NAMES
from aster.featurisation import ARMS, features, paired_against_morgan, summarise

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
CAFFEINE = "Cn1c(=O)c2c(ncn2C)n(C)c1=O"


def test_each_arm_produces_the_width_it_claims():
    widths = {arm: features([ASPIRIN, CAFFEINE], arm).shape[1] for arm in ARMS}
    assert widths["morgan"] == 2048
    assert widths["descriptors"] == len(NAMES)
    assert widths["size_only"] == 2
    assert widths["morgan_descriptors"] == 2048 + len(NAMES)


def test_an_unknown_arm_is_refused():
    with pytest.raises(ValueError, match="Unknown arm"):
        features([ASPIRIN], "quantum")


def test_features_are_returned_unscaled_so_the_scaler_can_fit_on_training_only():
    # Scaling here would leak the held-out distribution into training. The test
    # that catches that is "do raw magnitudes survive?".
    values = features([ASPIRIN], "descriptors")[0]
    assert values[NAMES.index("molecular_weight")] == pytest.approx(180.159, abs=0.01)


def case(size, seed, ratios, spearmans=None):
    spearmans = spearmans or {a: 0.5 for a in ARMS}
    return {"size": size, "seed": seed, "held_out": 50, "mean_predictor_mae": 1.0,
            "arms": {a: {"columns": 1, "mae": ratios[a], "normalised_mae": ratios[a],
                         "beats_mean_ratio": ratios[a], "spearman": spearmans[a]}
                     for a in ARMS}}


def test_summarise_averages_within_a_size_and_skips_the_skipped():
    rows = [case(32, 0, {"morgan": 0.9, "descriptors": 0.8,
                         "morgan_descriptors": 0.7, "size_only": 1.0}),
            case(32, 1, {"morgan": 0.7, "descriptors": 0.6,
                         "morgan_descriptors": 0.5, "size_only": 0.8}),
            {"size": 64, "seed": 0, "skipped": "insufficient rows at this size"}]
    summary = summarise(rows)
    assert [s["size"] for s in summary] == [32]
    assert summary[0]["cases"] == 2
    assert summary[0]["morgan.beats_mean_ratio"] == pytest.approx(0.8)
    assert summary[0]["descriptors.beats_mean_ratio"] == pytest.approx(0.7)


def test_summarise_leaves_out_an_undefined_spearman_rather_than_counting_it_as_zero():
    rows = [case(32, 0, {a: 0.8 for a in ARMS}, {**{a: 0.5 for a in ARMS}, "morgan": None}),
            case(32, 1, {a: 0.8 for a in ARMS}, {**{a: 0.5 for a in ARMS}, "morgan": 0.9})]
    assert summarise(rows)[0]["morgan.spearman"] == pytest.approx(0.9)


def test_the_paired_comparison_is_per_case_and_signed_so_negative_means_better():
    rows = [case(32, s, {"morgan": 0.90, "descriptors": 0.80,
                         "morgan_descriptors": 0.90, "size_only": 0.95})
            for s in range(10)]
    result = paired_against_morgan(rows, "descriptors")
    assert result["n"] == 10
    assert result["mean_difference"] == pytest.approx(-0.10)
    # Every case agrees, so the interval has no width and the call is clear.
    assert result["better_than_morgan"] is True


def test_a_consistent_improvement_too_small_to_resolve_is_not_called_better():
    # Alternating +0.2 and -0.3: mean is negative but the cases disagree wildly.
    rows = [case(32, s, {"morgan": 1.0, "descriptors": 1.2 if s % 2 else 0.7,
                         "morgan_descriptors": 1.0, "size_only": 1.0})
            for s in range(10)]
    result = paired_against_morgan(rows, "descriptors")
    assert result["mean_difference"] < 0
    assert result["better_than_morgan"] is False


def test_the_comparison_can_be_restricted_to_one_size():
    rows = ([case(32, s, {"morgan": 1.0, "descriptors": 0.8,
                          "morgan_descriptors": 1.0, "size_only": 1.0}) for s in range(5)]
            + [case(512, s, {"morgan": 0.6, "descriptors": 0.9,
                             "morgan_descriptors": 0.6, "size_only": 1.0}) for s in range(5)])
    assert paired_against_morgan(rows, "descriptors", 32)["mean_difference"] == pytest.approx(-0.2)
    assert paired_against_morgan(rows, "descriptors", 512)["mean_difference"] == pytest.approx(0.3)


def test_too_few_cases_to_compare_reports_the_count_rather_than_an_interval():
    rows = [case(32, 0, {a: 0.8 for a in ARMS})]
    assert paired_against_morgan(rows, "descriptors") == {"arm": "descriptors", "n": 1}
