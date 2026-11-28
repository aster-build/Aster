import numpy as np
import pytest

from aster.widening import paired, verdict

BAR = {"minimum_mean_difference": 1.0}


def case(target, task, policies):
    return {"case": f"{task}-x", "task": task, "target_id": target,
            "policies": {k: {"top_decile_found": v, "picks": 40} for k, v in policies.items()}}


def test_difference_is_scaled_to_forty_picks():
    # 20 picks in the run, so a gap of 2 compounds is +4 per 40 picks.
    rows = [{"case": "c", "task": "T_Ki", "target_id": "T",
             "policies": {"greedy": {"top_decile_found": 10, "picks": 20},
                          "diverse": {"top_decile_found": 12, "picks": 20}}}]
    assert paired(rows, "diverse")["by_case"]["mean_difference"] == pytest.approx(4.0)


def test_targets_are_the_unit_and_correlated_cases_do_not_inflate_the_count():
    # Six cases, two targets. Counting cases claims six independent draws; the
    # honest count is two, and the test pins that the two differ.
    rows = ([case("A", "A_Ki", {"greedy": 10, "diverse": 14}) for _ in range(3)]
            + [case("B", "B_Ki", {"greedy": 10, "diverse": 10}) for _ in range(3)])
    analysis = paired(rows, "diverse")
    assert analysis["cases"] == 6
    assert analysis["targets"] == 2
    assert analysis["by_case"]["n"] == 6
    assert analysis["by_target"]["n"] == 2
    # Same mean, because the targets are balanced; the precision claim differs.
    assert analysis["by_case"]["mean_difference"] == pytest.approx(2.0)
    assert analysis["by_target"]["mean_difference"] == pytest.approx(2.0)
    assert analysis["by_target"]["standard_error"] > analysis["by_case"]["standard_error"]


def test_a_policy_clears_the_bar_only_with_both_the_size_and_the_interval():
    strong = [case(f"T{i}", f"T{i}_Ki", {"greedy": 10, "diverse": 12}) for i in range(8)]
    assert verdict(paired(strong, "diverse"), BAR)["promoted"] is True
    # Same mean, but one target disagrees enough that the interval spans zero.
    noisy = ([case(f"T{i}", f"T{i}_Ki", {"greedy": 10, "diverse": 20}) for i in range(4)]
             + [case(f"S{i}", f"S{i}_Ki", {"greedy": 10, "diverse": 2}) for i in range(4)])
    assert verdict(paired(noisy, "diverse"), BAR)["promoted"] is False


def test_an_effect_inside_the_measured_floor_is_called_unresolvable_not_null():
    rows = ([case(f"T{i}", f"T{i}_Ki", {"greedy": 10, "diverse": 14}) for i in range(3)]
            + [case(f"S{i}", f"S{i}_Ki", {"greedy": 10, "diverse": 6}) for i in range(3)])
    result = verdict(paired(rows, "diverse"), BAR)
    assert result["promoted"] is False
    assert result["resolvable"] is False
    assert "NOT RESOLVABLE" in result["reason"]
    # The distinction that matters: silence is not evidence of absence.
    assert "not evidence the policy does nothing" in result["reason"]


def test_a_resolvable_effect_below_the_bar_is_reported_as_such():
    rows = [case(f"T{i}", f"T{i}_Ki", {"greedy": 10, "diverse": 10.5}) for i in range(10)]
    result = verdict(paired(rows, "diverse"), BAR)
    assert result["promoted"] is False and result["resolvable"] is True
    assert "below the pre-declared bar" in result["reason"]


def test_too_few_targets_to_judge_is_refused_rather_than_guessed():
    rows = [case("A", "A_Ki", {"greedy": 10, "diverse": 12})]
    assert verdict(paired(rows, "diverse"), BAR) == {
        "promoted": False, "reason": "Too few targets to judge."}


def test_a_policy_absent_from_a_case_is_skipped_not_counted_as_zero():
    rows = [case("A", "A_Ki", {"greedy": 10, "diverse": 12}),
            case("B", "B_Ki", {"greedy": 10})]
    assert paired(rows, "diverse")["cases"] == 1


def test_no_shared_cases_reports_nothing_rather_than_failing():
    assert paired([case("A", "A_Ki", {"diverse": 12})], "diverse") == {"cases": 0}
