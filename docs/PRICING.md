# Pricing a single compound

Aster is reliable at one job and unreliable at another, and until this study
the two were presented identically in the product.

- **Ranking.** "These eight compounds are the best of your pool" holds up.
  Greedy Morgan + ridge finds +10.87 more strongest-decile compounds per 40
  picks than random selection, measured over 54 replay cases. That is the one
  acquisition result in the project that clears its own detection floor of
  2.96, and it clears it by a factor of three.
- **Pricing.** "This compound will measure 7.2" does not hold up at the sizes
  Aster is built for. This document measures how badly, and what fixes it.

The distinction matters because a chemist reading the dashboard cannot tell
which of the two they are looking at. The number and the rank sit in the same
table, in the same typeface.

## What was measured

`aster/pricing.py` sweeps training-set size over 32, 64, 128, 256 and 512
measured compounds, on the three largest fresh MoleculeACE tasks
(CHEMBL234_Ki, CHEMBL233_Ki, CHEMBL244_Ki), five seeds each, 15 cases per
size. Tasks were ordered by row count and the largest taken; no outcome
entered the choice.

Three things are recorded at every size:

1. **`beats_mean_ratio`** — the model's mean absolute error divided by the
   error of a *no-chemistry* predictor that ignores structure entirely and
   predicts the training-set mean for everything. 1.0 means the model is
   worth nothing. 0.5 means it halves the error of knowing nothing.
2. **Interval half-width**, from split conformal prediction, beside the same
   no-chemistry predictor's half-width. A model whose intervals are no
   narrower has not learned anything a chemist can act on per compound.
3. **AUROC for detecting errors above 1 log unit**, for three uncertainty
   signals: bootstrap disagreement (what production uses), chemical novelty
   (distance to the measured set), and the Tanimoto GP's own posterior
   standard deviation. 0.5 is a coin flip.

The 1 log unit threshold and the AUROC framing are kept identical to
reliability-v1 so the numbers stay comparable with the 0.477 and 0.610 on
record there.

### The expectation, declared before the run

Written into the config before the sweep ran:

> The GP should beat bootstrap disagreement (AUROC 0.477 in reliability-v1)
> and land near chemical novelty (0.610), because it is novelty with a
> likelihood attached. Beating novelty widely would be a surprise worth
> checking for leakage.

That is what happened. No leakage check was needed.

## Results

| measured compounds | ridge vs no-chemistry | GP vs no-chemistry | ridge interval | no-chemistry interval | AUROC bootstrap | AUROC novelty | AUROC GP |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 32  | 0.859 | 0.850 | 2.55 | 2.75 | 0.476 | 0.611 | 0.610 |
| 64  | 0.813 | 0.797 | 2.10 | 2.32 | 0.475 | 0.628 | 0.636 |
| 128 | 0.766 | 0.723 | 2.08 | 2.28 | 0.520 | 0.641 | 0.646 |
| 256 | 0.751 | 0.668 | 1.85 | 2.21 | 0.565 | 0.636 | 0.652 |
| 512 | 0.752 | 0.600 | 1.76 | 2.22 | 0.581 | 0.619 | 0.654 |

Lower is better in the first four numeric columns; higher is better in the
last three.

### Three findings

**1. At 32 measurements the per-compound number is nearly worthless, and the
interval says so.** Ridge error is 0.859 of the no-chemistry baseline: knowing
the structure of every compound buys a 14% error reduction over predicting the
average of the 32 you already measured. The conformal interval is 2.55 log
units wide against the no-chemistry 2.75, so the chemistry narrows the honest
range by 7%. On a pKi scale where the whole interesting range is about 4 log
units, a ±2.55 interval does not distinguish a useful compound from a useless
one. **This is the quantitative version of the weakness, and it is a property
of the data volume, not a bug.**

**2. Ridge plateaus; the data does not.** Ridge improves to 0.751 at 256 and
then stops — 0.752 at 512, which is noise, not progress. The GP does not stop:
0.668 at 256, 0.600 at 512. So the answer to "is pricing data-limited or
method-limited" is **both, in sequence**: below about 128 measurements the data
is the binding constraint and no model choice rescues it; above about 256 the
*model* is the binding constraint and Morgan + ridge is leaving real accuracy
on the table.

**3. Production's uncertainty signal is the wrong one.** Bootstrap
disagreement — the spread across 16 resampled ridge fits — scores AUROC 0.476
at 32 measurements. That is *below* a coin flip at the size Aster is designed
for, and it reproduces reliability-v1's 0.477 on independent tasks, so it is
a real property and not a fluke of that study. It becomes mildly informative
only by 512 (0.581), which is past the point where anyone needs it. The GP's
posterior standard deviation scores 0.610 at 32 and rises to 0.654; it beats
bootstrap at every size and beats chemical novelty from 64 up.

The reason is structural. Bootstrap disagreement asks "do refits of my model
disagree here?" With 32 points, every refit is fitting noise, so they disagree
roughly at random. Chemical novelty asks "is this compound unlike anything I
measured?", which is a real question answerable from the pool alone. The
Tanimoto GP asks that question *and* attaches a likelihood to the answer,
which is why it should land near novelty rather than far above it — and did.

## The two fixes

### Method fix: `aster/gp.py`

A Gaussian process with a Tanimoto kernel, `k(a,b) = a·b / (|a| + |b| − a·b)`,
implemented as an sklearn `Kernel` subclass with log-space variance gradients
and a `WhiteKernel` noise term, wrapped in `TanimotoGP` whose `fit`/`predict`
signature matches the existing `ReliabilityModel` so it can be swapped in.

Two things the kernel enforces, both deliberately:

- **Binary fingerprints only.** The Tanimoto coefficient is positive definite
  for binary vectors; for count vectors it is not, and a non-PSD kernel gives
  a GP a covariance matrix it cannot factor. Passing counts raises
  `ValueError` rather than returning quiet nonsense.
- **float64 products.** The bit intersections are computed in float64 even
  though float32 would hold the counts exactly. A float32 kernel matrix is
  poorly conditioned for the Cholesky factorisation the GP fit performs, and
  it also destroys the 1e-6 perturbation a numeric-derivative test uses. The
  gradient test is what caught this; it was a real conditioning bug, not a
  test artifact.

`TanimotoGP` is **not** promoted into production selection by this change. It
is a measured candidate with a documented advantage at a size Aster does not
yet operate at, and promotion needs the same bar as everything else.

### Product fix: rank first, number second

The method fix cannot help a user with 40 measured compounds, because at that
size nothing can. So the product stops presenting the number as if it were
the finding.

- `conformal.mean_predictor` computes the no-chemistry interval on the same
  data, so Aster can answer "is my interval actually narrower than knowing
  nothing?" per campaign rather than per study.
- `campaign.propose` attaches `narrower_than_mean_predictor` and a
  `value_guidance` string. When the answer is no, or when there are too few
  measurements to tell, the guidance reads *"Use the ranking, not the number."*
- Every recommendation carries a `comparison` block: its rank in the pool,
  the pool size, the fraction of the pool it beats, and the nearest measured
  compound with that compound's value and Tanimoto similarity. That is what a
  chemist can actually act on — "better than 94% of your pool, and the closest
  thing you have measured is 8.1".
- The dashboard leads with **Ranked above 94% of pool** and demotes the
  prediction to a muted secondary line, with the guidance sentence printed
  beneath the evidence grid when it applies.

`tests/test_pricing_guidance.py::test_adding_the_comparison_changed_no_pick`
pins the thing that would make this fix dishonest: the guidance is presentation
only. It does not alter which compounds Aster selects.

## Limits of this study

Three tasks is not a sample of drug discovery. The held-out set is the
published MoleculeACE split rather than a time split, so these numbers are
optimistic relative to prospective use — a temporal split is the harder test
and `docs/TEMPORAL_RESULTS.md` is where that lives. Seeds within a task are
correlated, so the 15 cases per size are not 15 independent draws and the
by-size standard errors are not reported for that reason. Read the direction
of each curve rather than its absolute level.

The one claim this study makes strongly is the comparative one: at every size,
the GP's uncertainty orders risk better than the bootstrap signal production
ships. That comparison is paired within case and split, so it is the part
least exposed to the limits above.

## Follow-up: the implied remedy does not work

The explanation above — that 32 examples cannot pin down which of 2048 sparse
features matter — implies that a smaller description should do better at small
sizes. `docs/FEATURISATION.md` tested that with twelve whole-molecule properties
and it is false: 12 features score 0.980 against the no-chemistry floor at n=32
where 2048 score 0.859, and 2 size-only features score 0.997. Feature count is
not the binding constraint, so the diagnosis here should be read narrowly as
"the number of measurements is the limit", not as "the representation is too
large".
