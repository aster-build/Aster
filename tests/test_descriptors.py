import numpy as np
import pytest

from aster.descriptors import NAMES, SIZE_ONLY, describe, joined

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
BENZENE = "c1ccccc1"
CAFFEINE = "Cn1c(=O)c2c(ncn2C)n(C)c1=O"


def test_every_declared_descriptor_produces_a_column():
    values = describe([ASPIRIN, BENZENE])
    assert values.shape == (2, len(NAMES))
    assert np.isfinite(values).all()


def test_the_values_are_the_real_chemistry_and_not_placeholders():
    values = describe([ASPIRIN])[0]
    at = dict(zip(NAMES, values))
    assert at["molecular_weight"] == pytest.approx(180.159, abs=0.01)
    assert at["heavy_atoms"] == 13
    assert at["aromatic_rings"] == 1
    # Aspirin has one donor, the carboxylic acid OH.
    assert at["hbond_donors"] == 1


def test_a_greasy_molecule_scores_higher_logp_than_a_polar_one():
    # The ordering is the whole reason logp is in the set, so pin the ordering
    # rather than the absolute values, which depend on RDKit's parameterisation.
    greasy, polar = describe([BENZENE, CAFFEINE])
    index = NAMES.index("logp")
    assert greasy[index] > polar[index]
    surface = NAMES.index("polar_surface_area")
    assert polar[surface] > greasy[surface]


def test_an_unparseable_structure_raises_rather_than_returning_zeros():
    # A row of zeros is indistinguishable from a real molecule of zero weight,
    # which would quietly corrupt a training set.
    with pytest.raises(ValueError, match="Invalid structure"):
        describe([ASPIRIN, "not a molecule"])


def test_the_size_only_control_returns_just_the_two_size_columns():
    values = describe([ASPIRIN, CAFFEINE], SIZE_ONLY)
    assert values.shape == (2, 2)
    assert values[:, 0] == pytest.approx([180.159, 194.194], abs=0.01)


def test_requesting_an_unknown_descriptor_is_refused():
    with pytest.raises(ValueError, match="Unknown descriptors"):
        describe([ASPIRIN], ("molecular_weight", "melting_point"))


def test_descriptors_must_be_requested_in_the_declared_order():
    # Saved artifacts record values without names, so a caller that assumed its
    # own column order would mislabel every number it read back.
    with pytest.raises(ValueError, match="DESCRIPTORS order"):
        describe([ASPIRIN], ("heavy_atoms", "molecular_weight"))


def test_joining_puts_the_descriptors_after_every_fingerprint_bit():
    morgan = np.array([[1, 0, 1], [0, 1, 0]], dtype=np.uint8)
    combined = joined([ASPIRIN, CAFFEINE], morgan)
    assert combined.shape == (2, 3 + len(NAMES))
    assert combined[:, :3] == pytest.approx(morgan.astype(float))
    assert combined[:, 3:] == pytest.approx(describe([ASPIRIN, CAFFEINE]))


def test_joining_a_mismatched_count_is_refused_rather_than_broadcast():
    with pytest.raises(ValueError, match="does not match"):
        joined([ASPIRIN], np.zeros((2, 3), dtype=np.uint8))
