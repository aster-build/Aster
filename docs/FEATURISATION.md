# featurisation-v1: a smaller description does not price better

`docs/PRICING.md` measured that at 32 measured compounds, Morgan fingerprints
plus ridge beat a no-chemistry predictor by only 14%, and explained it as a
shortage of data: 32 examples cannot pin down which of 2048 sparse features
matter. The natural remedy implied by that explanation is a smaller
description. This study tested it and the remedy does not work.

Config and runner: `aster/descriptors.py`, `aster/featurisation.py`. Output:
`artifacts/featurisation-v1/`. Same three tasks, five sizes, five seeds and
`SeedSequence` as the pricing study, so the `morgan` arm sits on the identical
splits.

## Arms

| arm | description | columns |
|---|---|---:|
| `morgan` | Morgan bits, radius 2 — the incumbent and the control | 2048 |
| `descriptors` | twelve whole-molecule properties | 12 |
| `morgan_descriptors` | both blocks concatenated | 2060 |
| `size_only` | molecular weight and heavy-atom count | 2 |

## Results

Error against the no-chemistry floor (model MAE divided by the MAE of
predicting the training mean; 1.00 means worth nothing, lower is better):

| n | morgan | descriptors | morgan + descriptors | size only |
|---:|---:|---:|---:|---:|
| 32 | **0.859** | 0.980 | 0.856 | 0.997 |
| 64 | **0.813** | 0.963 | 0.810 | 0.993 |
| 128 | **0.766** | 0.918 | 0.765 | 0.980 |
| 256 | **0.751** | 0.916 | 0.749 | 0.981 |
| 512 | **0.752** | 0.907 | 0.749 | 0.977 |

Ranking quality on the held-out set (Spearman against truth, higher better):

| n | morgan | descriptors | morgan + descriptors | size only |
|---:|---:|---:|---:|---:|
| 32 | **0.452** | 0.282 | 0.458 | 0.135 |
| 64 | **0.522** | 0.323 | 0.528 | 0.174 |
| 128 | **0.581** | 0.353 | 0.583 | 0.197 |
| 256 | **0.617** | 0.381 | 0.620 | 0.190 |
| 512 | **0.652** | 0.392 | 0.654 | 0.200 |

The `morgan` column reproduces `docs/PRICING.md`'s ridge figures to three
decimal places at all five sizes, which is the intended check that the two
studies are measuring the same thing on the same splits.

## Against what was declared

The five expectations were committed in `aster/featurisation.py` before the run
and copied into `summary.json`.

1. **"`descriptors` beats `morgan` on error at 32 and 64, by a small margin."**
   **Wrong, and in the opposite direction.** Paired per case, `descriptors` is
   worse by **+0.122** at n=32 (95% interval [+0.080, +0.163]) and worse at
   every other size. The margin is an order of magnitude larger than the "small
   margin" predicted, with the sign reversed. At n=32 the twelve properties beat
   the no-chemistry floor by 2%, against Morgan's 14%.
2. **"`morgan` overtakes `descriptors` by 256."** Technically satisfied and
   worthless as a prediction: `morgan` was never behind, so there was nothing to
   overtake.
3. **"`morgan_descriptors` is at least as good as the better of the two at every
   size."** Correct. It is ahead of `morgan` at all five sizes, but by 0.002 to
   0.003, and the paired interval excludes zero only at n=512. Adding twelve
   properties to 2048 bits is free and buys essentially nothing.
4. **"`size_only` captures a substantial share of whatever `descriptors`
   achieves."** Moot, because `descriptors` achieved nothing to share — but the
   arm still did its job, in the other direction. `size_only` sits at 0.977 to
   0.997, which is **no better than ignoring the molecule entirely**, and its
   ranking correlation is 0.135 to 0.200. So on these three targets, size
   carries almost no potency signal. The 15-PGDH worry that motivated the arm
   does not apply here, and that matters: it rules out the alternative reading
   of Morgan's advantage, which is now attributable to chemistry rather than to
   size. A control that comes back negative has still removed a competing
   explanation.
5. **"On ranking, `morgan` holds up better than it does on error."** Correct,
   and the clearest result in the study. At n=32, Morgan's error advantage over
   descriptors is 0.859 against 0.980 — about 14% of the way to the floor —
   while its ranking advantage is 0.452 against 0.282, a 60% higher
   correlation. Whatever Morgan knows, it is disproportionately useful for
   ordering compounds.

## What this means for the diagnosis

The explanation in `docs/PRICING.md` needs narrowing. "32 examples cannot pin
down which of 2048 features matter" predicts that fewer features would help,
and they do not: 12 features do substantially worse than 2048 at the same 32
examples, and 2 features do worse still. Feature count is not the binding
constraint, and compressing the description is not a lever.

The better reading is that the information required simply is not present in
bulk properties. Potency within and across these series depends on specific
substructures — which group sits where on which ring — and that is exactly what
a fingerprint records and what a whole-molecule average destroys. Weight,
greasiness and polar surface area describe a molecule's gross character, and
two compounds identical in all twelve can differ by a hundredfold in potency.

So the 14% ceiling at n=32 is a limit on how much **any** description buys from
32 labels, not an artifact of the description Aster chose. The binding
constraint is the number of measurements.

## Consequences

- **Production keeps Morgan fingerprints**, now with a measured alternative
  behind them rather than an untested assumption.
- **The descriptor direction is closed**, cheaply and on the record. It cost one
  module and about ten minutes of compute to rule out, which is the right price
  for a plausible idea.
- `morgan_descriptors` is not worth adopting. A 0.002 improvement that resolves
  at one size out of five is not a reason to carry twelve more columns, two more
  dependencies on RDKit descriptor implementations, and another thing to explain.
- `aster/descriptors.py` stays in the tree because the descriptors are useful
  for *describing* a pool to a user — telling a chemist that a recommended
  compound is unusually heavy or unusually greasy is worth doing, and is a
  separate job from prediction.

## Limits

Three tasks, all Ki, all aminergic receptors, which is the narrowest part of
this result: bulk properties may carry more signal on endpoints where size and
lipophilicity drive the measurement directly, such as solubility, permeability
or clearance. Nothing here argues against descriptors for ADMET endpoints, only
against them for potency on these targets. The held-out set is the published
split rather than a time split, and seeds within a task are correlated. The
paired arm comparison is the claim; the absolute levels are not.
