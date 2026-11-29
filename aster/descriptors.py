"""Twelve whole-molecule properties, as an alternative to 2048 substructure bits.

A Morgan fingerprint describes a molecule by which atom arrangements it
contains: 2048 yes/no answers, almost all of them zero for any one compound.
With 32 measured compounds, there is not enough data to work out which of those
2048 answers matter, and `docs/PRICING.md` measures the consequence — at that
size the per-compound number beats a no-chemistry predictor by only 14%.

This module offers the opposite trade. Instead of 2048 sparse and specific
features, twelve dense and general ones: how big the molecule is, how greasy,
how much of its surface is polar, how flexible, how aromatic. Every compound
has a real value for each. The hypothesis is that twelve well-chosen numbers can
be estimated from 32 examples where 2048 cannot.

The descriptors below are the standard Lipinski and Veber set plus two
complexity terms. They were chosen for chemical reasons, written down here, and
not selected by trying combinations against the outcome:

- `molecular_weight`, `heavy_atoms` — size. Binding affinity rises with size
  across a diverse pool, which is both a real effect and a trap; see SIZE_ONLY.
- `logp`, `molar_refractivity` — lipophilicity and polarisability, the two bulk
  properties most often predictive of potency.
- `polar_surface_area`, `hbond_donors`, `hbond_acceptors` — capacity to make
  the specific polar contacts that hold a ligand in a pocket.
- `rotatable_bonds`, `fraction_sp3` — flexibility and three-dimensionality. A
  rigid, flat molecule and a floppy, puckered one of the same weight behave
  differently.
- `rings`, `aromatic_rings` — scaffold content.
- `bertz_complexity` — topological complexity, as a catch-all for structural
  elaboration that the others miss.

SIZE_ONLY exists because of a trap worth naming. Across a chemically diverse
set, bigger molecules tend to bind more tightly, so a model given only
molecular weight and heavy-atom count can look respectable without knowing any
chemistry at all. One published 15-PGDH analysis found heavy-atom count alone
reached Spearman 0.55 on a target where a structure-based affinity model reached
0.31. If the twelve descriptors score no better than SIZE_ONLY, then whatever
they achieve is a size trend rather than chemistry, and it will not help a
chemist choose between compounds of similar size — which is the choice they
actually face. Measuring that is the point of including it.

Descriptors are returned unscaled. Every consumer here puts them through
StableRidge("standard", ...), which fits a StandardScaler on the training rows
only; scaling them globally would leak the held-out set's distribution.
"""
from __future__ import annotations

import numpy as np
from rdkit import Chem
from rdkit.Chem import Crippen, Descriptors, rdMolDescriptors

# Order is fixed. A column's position is part of this module's contract, because
# saved artifacts record values and not names.
DESCRIPTORS: tuple[tuple[str, object], ...] = (
    ("molecular_weight", Descriptors.MolWt),
    ("heavy_atoms", Descriptors.HeavyAtomCount),
    ("logp", Crippen.MolLogP),
    ("molar_refractivity", Crippen.MolMR),
    ("polar_surface_area", rdMolDescriptors.CalcTPSA),
    ("hbond_donors", rdMolDescriptors.CalcNumHBD),
    ("hbond_acceptors", rdMolDescriptors.CalcNumHBA),
    ("rotatable_bonds", rdMolDescriptors.CalcNumRotatableBonds),
    ("fraction_sp3", rdMolDescriptors.CalcFractionCSP3),
    ("rings", rdMolDescriptors.CalcNumRings),
    ("aromatic_rings", rdMolDescriptors.CalcNumAromaticRings),
    ("bertz_complexity", Descriptors.BertzCT),
)

NAMES: tuple[str, ...] = tuple(name for name, _ in DESCRIPTORS)

# The two columns that encode nothing but size, used as the control arm.
SIZE_ONLY: tuple[str, ...] = ("molecular_weight", "heavy_atoms")


def describe(structures: list[str], names: tuple[str, ...] | None = None) -> np.ndarray:
    """Whole-molecule properties, one row per structure, in DESCRIPTORS order.

    Raises on an unparseable structure rather than returning a row of zeros,
    which would be indistinguishable from a real molecule of zero weight.
    """
    wanted = NAMES if names is None else tuple(names)
    unknown = set(wanted) - set(NAMES)
    if unknown:
        raise ValueError(f"Unknown descriptors: {sorted(unknown)}")
    functions = [function for name, function in DESCRIPTORS if name in wanted]
    order = [name for name in NAMES if name in wanted]
    if order != list(wanted):
        # Callers get DESCRIPTORS order whatever order they asked in, so say so
        # rather than silently returning columns in an order they did not expect.
        raise ValueError(f"Descriptors must be requested in DESCRIPTORS order: {order}")

    rows = []
    for structure in structures:
        molecule = Chem.MolFromSmiles(structure)
        if molecule is None:
            raise ValueError(f"Invalid structure passed to descriptor generator: {structure!r}")
        rows.append([float(function(molecule)) for function in functions])
    values = np.asarray(rows, dtype=np.float64)
    if not np.isfinite(values).all():
        column = NAMES[int(np.argwhere(~np.isfinite(values))[0][1])]
        raise ValueError(f"Descriptor {column} produced a non-finite value")
    return values


def joined(structures: list[str], morgan: np.ndarray) -> np.ndarray:
    """Morgan bits and descriptors side by side, as one matrix.

    The bits are 0/1 and the descriptors span hundreds, so this is only safe
    downstream of a standardising scaler. StableRidge("standard", ...) is one.
    """
    properties = describe(structures)
    if len(properties) != len(morgan):
        raise ValueError("Structure count does not match the fingerprint matrix")
    return np.hstack([np.asarray(morgan, dtype=np.float64), properties])
