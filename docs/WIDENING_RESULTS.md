# widening-v1 results

252 replay cases over 21 datasets and 20 protein targets, none of which Aster
had previously used for development or evaluation. Config: `configs/widening-v1.json`
and `configs/widening-data-v1.json`. Runner: `aster/widening.py`. Raw output:
`artifacts/widening-v1/`.

Policy weights were copied from reliability-v1 without retuning, and the
promotion bar — a mean difference of at least +1.0 strongest-decile compounds
per 40 picks, with a 95% interval excluding zero — was fixed in the config
before the run.

## What was predicted, and what happened

`docs/EVALUATION_WIDENING.md` and the study config both recorded the expected
outcome in advance:

> 20 independent targets takes the floor only to about 2.0, and detecting the
> diversity penalty's +0.83 would need roughly 114 targets. So the expected
> result is that no policy clears the bar AND that the study cannot rule out a
> real effect of the size previously observed.

The first half held. **The second half did not, and that is the finding.**

## Results

Differences are against greedy, paired on identical task, protocol, seed and
support size, scaled to 40 picks. `mde` is the minimum detectable effect: the
smallest real difference this study has a reasonable chance of noticing.

| policy | by case | by target (honest) | 95% interval, by target | mde, by target | verdict |
|---|---:|---:|---:|---:|---|
| diverse | +0.02 | **+0.00** | [−0.32, +0.33] | 0.46 | not resolvable |
| explore | −0.23 | −0.21 | [−0.58, +0.16] | 0.53 | not resolvable |
| explore_diverse | −0.30 | −0.28 | [−0.74, +0.18] | 0.65 | not resolvable |
| random | −14.08 | −13.87 | [−15.98, −11.77] | 3.01 | below bar |

### 1. The measured floor is four times better than predicted

Predicted 2.0 by extrapolation; measured **0.46** by target for the diversity
comparison. The extrapolation assumed the per-target spread of this metric on
potency tasks resembles what `docs/MODEL_BRACKET.md` measured on ExpansionRx
ADMET endpoints. That assumption was flagged `UNVERIFIED` in
`scripts/widening_feasibility.py` when it was written, and it was wrong in the
favourable direction: counting strongest-decile compounds found on potency data
is a less noisy measurement than the bracket's metric.

The pilot is what surfaced this, on three targets instead of twenty-one, which
is the entire reason the protocol required one.

### 2. The diversity penalty's +0.83 does not replicate, and this study could see it

The floor of 0.46 sits below 0.83, so this study was powered to detect an
effect of the size reliability-v1 measured. The by-target 95% interval is
**[−0.32, +0.33]**, which excludes +0.83 comfortably.

This is a statement about +0.83, not a statement about zero. The measured mean
of +0.00 is itself inside the floor, so an effect smaller than 0.46 remains
entirely possible and nothing here establishes that the diversity penalty does
nothing. What the study does establish is that the earlier figure was too
large, which is the ordinary fate of an effect first measured on three targets.

The reporting had to be corrected to say this. The first version of
`verdict()` printed, as a fixed string, that "an effect the size reliability-v1
saw (+0.83) would be invisible here" — a sentence written while the planning
arithmetic predicted a floor of 2.0, and false beside the data it was printed
with. `reference_note()` now derives the claim from the measured floor and
interval and distinguishes three cases: the earlier effect is inside this
study's floor, inside its interval, or excluded by it. Hard-coding the
conclusion of a measurement is a mistake worth naming once in the open.

### 3. Clustering by target mattered much less than warned, except where the effect is large

The study's `independence_warning` was that counting 252 cases rather than 20
targets would overstate precision. Measured, the inflation is small for the
near-zero comparisons and large for the one real effect:

| policy | standard error, by case | standard error, by target | ratio |
|---|---:|---:|---:|
| diverse | 0.155 | 0.165 | 1.06 |
| explore | 0.157 | 0.190 | 1.21 |
| explore_diverse | 0.182 | 0.233 | 1.28 |
| random | 0.443 | 1.075 | **2.43** |

Replays of the same target behave almost independently when the two policies
being compared are nearly identical, because the paired difference is then
mostly per-case noise rather than a per-target property. When the policies
differ a lot, as greedy against random, how much better greedy does *is* a
property of the target, the replays within a target agree with each other, and
counting cases overstates precision by a factor of 2.4.

So the warning was correct in the case where it mattered, and would have been
overcautious applied uniformly. Both columns stay in the output.

### 4. Greedy beats random on 20 fresh targets

−13.87 compounds per 40 picks for random against greedy, 95% interval
[−15.98, −11.77], on targets Aster had never seen. The nearest comparable
figures on record are +10.87 from reliability-v1 and +5.9 from the temporal
holdout. This is the project's one large effect, and the widest independent
confirmation of it so far.

The verdict function reports it as "below bar" because the bar is one-sided and
asks whether a *candidate beats greedy*. Random is the mandatory floor arm, not
a candidate, and a large negative number there is the result working as
intended.

## What this does not settle

The three candidate policies are all inside the measured floor, so the study
cannot distinguish any of them from greedy. Effects below about 0.5 compounds
per 40 picks remain possible for all three, and establishing one would need
roughly 60 to 70 independent targets at this spread — more than public,
uninspected potency data contains.

The benchmark also includes several related aminergic receptors that share
chemistry, so the effective number of independent targets is below 20 and the
true floors are slightly worse than the table states. The direction of that
bias is known; its size is not.

The practical consequence: **production stays greedy.** Three candidate
policies have now been measured against it on fresh data and none has shown an
advantage this evaluation can see. Further acquisition-function work should be
treated as unfalsifiable at Aster's current evaluation scale until the scale
changes.

## Reproducing the analysis

The 252 replays take about an hour. To re-derive the analysis and verdicts from
the stored cases without replaying anything:

```
python -m aster.widening --out artifacts/widening-v1 --reanalyse
```
