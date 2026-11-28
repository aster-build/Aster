"""The round must say whether the number it displays has earned its place.

Aster ranks well and prices badly. These tests pin the two pieces that make the
interface able to say so honestly: the no-chemistry comparison in
aster.conformal, and the guidance and comparison fields the round records.
"""
import csv

import numpy as np
import pytest

from aster import conformal
from aster.campaign import VALUE_GUIDANCE, create, propose


def csv_file(path, fields, rows):
    with path.open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return path


@pytest.fixture
def campaign(tmp_path):
    measured = csv_file(tmp_path / 'measured.csv', ['compound_id', 'smiles', 'value'],
                        [{'compound_id': f'm{i:02}', 'smiles': 'C' * (i + 1), 'value': 5 + i / 32}
                         for i in range(32)])
    candidates = csv_file(tmp_path / 'candidates.csv', ['compound_id', 'smiles'],
                          [{'compound_id': f'c{i:02}', 'smiles': 'C' * (i + 1) + 'N'}
                           for i in range(24)])
    path = tmp_path / 'campaign.sqlite'
    create(path, measured, candidates, name='Test', assay='assay-1', endpoint='pKi')
    return path


def test_mean_predictor_half_width_uses_the_same_quantile_rank():
    y = np.linspace(4.0, 9.0, 40)
    seed = conformal.seed_from('fixture')
    floor = conformal.mean_predictor(y, seed)
    fit_rows, calibration_rows = conformal.split(len(y), seed)
    expected = np.sort(np.abs(float(np.mean(y[fit_rows])) - y[calibration_rows]))
    rank = conformal.quantile_rank(len(calibration_rows))
    assert floor['half_width'] == pytest.approx(float(expected[rank - 1]))
    assert 'no chemistry' in floor['reason']


def test_mean_predictor_refuses_rather_than_inventing_a_width():
    floor = conformal.mean_predictor(np.array([5.0, 6.0, 7.0]), seed=1)
    assert floor['half_width'] is None
    assert 'Too few' in floor['reason']


def test_round_records_whether_the_value_beat_a_predictor_with_no_chemistry(campaign):
    uncertainty = propose(campaign)['uncertainty']
    assert uncertainty['mean_predictor']['half_width'] is not None
    assert uncertainty['narrower_than_mean_predictor'] in (True, False)
    expected = uncertainty['half_width'] < uncertainty['mean_predictor']['half_width']
    assert uncertainty['narrower_than_mean_predictor'] is bool(expected)


def test_guidance_matches_the_comparison_and_always_names_the_ranking(campaign):
    uncertainty = propose(campaign)['uncertainty']
    assert uncertainty['value_guidance'] == VALUE_GUIDANCE[uncertainty['narrower_than_mean_predictor']]
    assert 'ranking' in uncertainty['value_guidance']


def test_guidance_for_a_losing_or_uncalibrated_round_sends_the_reader_to_the_ranking():
    for verdict in (False, None):
        assert VALUE_GUIDANCE[verdict].startswith('Use the ranking, not the number.')
    assert VALUE_GUIDANCE[True].startswith('The ranking is what this round is for.')


def test_every_recommendation_carries_a_comparison_that_needs_no_predicted_value(campaign):
    proposal = propose(campaign)
    size = len(proposal['slate'])
    for row in proposal['recommendations']:
        comparison = row['comparison']
        assert comparison['pool_size'] == size
        assert 1 <= comparison['pool_rank'] <= size
        assert 0.0 <= comparison['ranked_above_fraction_of_pool'] <= 1.0
        # The comparison must stand on its own, so the fields a reader needs are
        # present here and not only beside the number.
        assert comparison['nearest_measured_id'].startswith('m')
        assert comparison['nearest_measured_value'] is not None
        assert 0.0 <= comparison['nearest_measured_similarity'] <= 1.0


def test_the_top_pick_ranks_above_more_of_the_pool_than_the_last_pick(campaign):
    rows = propose(campaign)['recommendations']
    assert rows[0]['comparison']['pool_rank'] < rows[-1]['comparison']['pool_rank']
    assert (rows[0]['comparison']['ranked_above_fraction_of_pool']
            > rows[-1]['comparison']['ranked_above_fraction_of_pool'])


def test_adding_the_comparison_changed_no_pick(campaign):
    # The whole change is reporting. If it moved a pick it would invalidate every
    # earlier milestone, so this asserts the picks are still the top of the ranking.
    proposal = propose(campaign)
    picked = [row['compound_id'] for row in proposal['recommendations']]
    top = [entry['compound_id'] for entry in proposal['slate'][:len(picked)]]
    assert picked == top
