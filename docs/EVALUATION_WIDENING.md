# Widening the evaluation: what is available, and what it can and cannot settle

> **Outcome recorded 29 November 2026.** The run is done and the arithmetic
> below was pessimistic: the measured by-target floor is 0.46 rather than the
> ~2.0 predicted here, because the per-target spread assumption borrowed from
> docs/MODEL_BRACKET.md does not transfer to this metric. Read
> docs/WIDENING_RESULTS.md for what the study could and could not establish.
> The planning arithmetic is kept unchanged below as the record of what was
> predicted before the run.

Aster's evaluation cannot see the effects Aster is trying to measure. This
document records how far that can be fixed with public data, answers the
question *before* committing to a long run, and states the protocol for the run
that follows.

## The problem, in one table

`docs/MODEL_BRACKET.md` priced the batch-selection comparison before running it:
from 54 cases it can detect **2.96 extra compounds per 40-assay batch**, and
resolving one extra compound would take roughly 468 cases. Set every
acquisition-policy effect Aster has measured against that floor:

| Change measured | Effect per 40 assays | Visible? |
|---|---:|---|
| Greedy ranking vs random, 3 fresh targets | +10.87 | yes |
| Greedy ranking vs random, temporal holdout | +5.9 | yes |
| **Detection floor at 54 cases** | **2.96** | — |
| Diversity penalty (`reliability-v1`) | +0.83 | no |
| Censored values (per 32 assays) | +0.65 | no |
| Literature evidence at 40 seeds | +0.03 | no |
| Exploration policy, UCB (`reliability-v1`) | −0.12 | no |

Only the finding that ranking beats random clears the floor, and the two rows
that clear it are the same finding measured twice. Everything else sits in a band
the evaluation cannot distinguish from nothing.

## What is available

`scripts/widening_feasibility.py` enumerates the MoleculeACE benchmark at the
revision already pinned in `configs/broader-v1.json`, so the three tasks Aster
has replayed before are byte-identical here and old numbers stay comparable.
Report: `artifacts/widening-feasibility/feasibility.json`.

| | Count |
|---|---:|
| Benchmark datasets reachable | 30 of 30 |
| Distinct ChEMBL targets | 29 |
| Total measurements | 48,714 |
| Smallest / largest dataset | 615 / 3,657 rows |
| Eligible by size (≥ 300 rows) | 30 |
| Already inspected, so excluded | 9 datasets |
| **Fresh** | **21 datasets, 20 targets** |

The nine exclusions are not optional. `docs/RELIABILITY_RESULTS.md` states that
its fresh targets "are now inspected and cannot be called blind tests of
subsequent changes", and the same applies to anything used for development or
model selection: CHEMBL1862, CHEMBL1871 and CHEMBL2034 from `broader-v1`;
CHEMBL238, CHEMBL287 and CHEMBL4005 from `reliability-v1`; CHEMBL214, CHEMBL262
and CHEMBL4203 from `stability-v1`.

ChEMBL itself is **not** reachable from the build container — `www.ebi.ac.uk`
fails to connect, as does Zenodo. `raw.githubusercontent.com` and
`huggingface.co` both work, which is why MoleculeACE is the available source and
a direct ChEMBL curation is not.

## What that buys, and the part worth reading twice

The independent unit is a **target**, not a case. Replays of one target under
different seeds are correlated draws: they tighten the interval around a number
that still describes one target. `docs/RELIABILITY_RESULTS.md` gives the same
warning about its own 252 replays, and `docs/TEMPORAL_RESULTS.md` about its nine
endpoints from one company in one disease area.

Taking the bracket's 9 endpoints and 2.96 floor as the reference point, and
assuming precision scales as the square root of independent targets:

| To detect | Independent targets needed | Available fresh |
|---|---:|---:|
| 2.0 compounds per 40 assays | 20 | **20** |
| 1.0 | 79 | 20 |
| 0.83 (the diversity effect) | 114 | 20 |
| 0.65 (the censoring effect) | 187 | 20 |

**Using every fresh target MoleculeACE has takes the floor from about 2.96 to
about 2.0. That still does not make a single one of the unresolved acquisition
effects visible.** Detecting the diversity penalty's +0.83 would take roughly 114
independent targets, about five and a half times what this source can supply.

So the honest conclusion is a negative one, and it is more useful than the run it
cancels: **retrospective replay on the public potency data available to this
project cannot settle whether Aster's acquisition-policy choices help.** That is
not a reason to stop widening — see what it is still worth, below — but it is a
reason to stop treating "run more replays" as the route to answering those
questions.

Two caveats on the arithmetic itself, in the direction of less confidence. It
assumes the per-target spread of the hits metric on these potency tasks resembles
what the bracket measured on ExpansionRx ADMET endpoints, which is unverified and
is the first thing the pilot below replaces. And it treats targets as fully
independent, which they are not: MoleculeACE's targets include several related
aminergic receptors that share chemistry, so the effective count is lower than
20 and the real floor is therefore somewhat worse than 2.0.

## What widening is still worth

1. **It halves the floor.** 2.96 to about 2.0 is real, and it moves the model
   comparison — whose floor is 0.10 normalised error units at 54 cases — into
   territory where small accuracy differences are resolvable.
2. **It supplies blind targets, which Aster is short of.** Nine of the 29
   available targets are burned. Twenty fresh ones is the project's entire
   remaining stock of genuinely uninspected public potency data, and spending it
   deliberately on a pre-declared question is better than spending it piecemeal.
3. **It tests the generalisation of every existing result.** Each load-bearing
   finding so far rests on three to nine targets. Twenty is not many, but it is
   the difference between "we saw this on three targets" and "we saw this across
   twenty".
4. **It makes the negative above quantitative rather than speculative.** After
   the run, the minimum detectable effect is a measured number for this data
   rather than an extrapolation from a different endpoint type.

## Protocol, declared before the run

Fixed here so that the run cannot be graded against a bar chosen afterwards.
This matters more than usual: every credible negative result Aster has is
credible because its threshold was set first, and `reliability-v1` explicitly
refused to promote a policy that beat greedy by 0.83 against a pre-declared bar
of 1.00.

- **Question.** Across 21 fresh MoleculeACE tasks, does any of the three
  unpromoted selection policies — diversity penalty, UCB exploration, or the two
  combined — beat greedy Morgan + ridge on strongest-decile compounds found per
  40 picks?
- **Arms.** `greedy` (the production default), `diversity`, `exploration`,
  `exploration_diversity`, and `random`. The random arm is mandatory in every
  comparison.
- **Primary metric.** Strongest-decile compounds found per 40 picks, paired
  per task and seed against greedy.
- **Secondary metric.** Audit mean absolute error on a held-out set.
- **Bar.** A policy is promoted only if its paired mean difference against
  greedy is **at least +1.00 compounds per 40 picks** and the 95% interval
  excludes zero. This is the same bar `reliability-v1` used, kept deliberately
  so the two studies are comparable.
- **Reporting.** The measured minimum detectable effect is printed beside every
  mean difference. A result inside the floor is reported as "not resolvable at
  this scale", never as equivalence and never as a null.
- **No retuning.** Policy hyperparameters are frozen at the `reliability-v1`
  values. A policy that needs new tuning is a new policy and does not belong in
  this run.
- **Pilot first.** Three tasks, all arms, to measure the per-target spread and
  replace the assumed floor with a measured one. If the measured floor is worse
  than 2.0, the full run is reported as under-powered before it is launched
  rather than after.

## Sources

MoleculeACE: [repository](https://github.com/molML/MoleculeACE),
[activity-cliff paper](https://doi.org/10.1021/acs.jcim.2c01073). The repository
licence is MIT; the underlying ChEMBL measurements keep their own attribution and
ShareAlike terms, and data terms cannot be inferred from a code licence.

Related: [`MODEL_BRACKET.md`](MODEL_BRACKET.md) for the power accounting this
builds on, [`RELIABILITY_RESULTS.md`](RELIABILITY_RESULTS.md) for the policies
and the pre-declared bar, [`TEMPORAL_RESULTS.md`](TEMPORAL_RESULTS.md) for the
independence warning.
