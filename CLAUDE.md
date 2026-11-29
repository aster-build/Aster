# Working in this repository

Standing instructions for Claude. These are requirements, not suggestions.

## Commits

**Every commit is authored under Nicole's name.** Before the first commit in a
fresh environment:

```
git config user.name "Nicole Lee"
git config user.email "nicole.lee@berkeley.edu"
```

Check it with `git log -1 --format='%an <%ae>'` before pushing. An author of
`Claude <noreply@anthropic.com>` is wrong and has to be fixed before the commit
leaves the machine — `git commit --amend --reset-author` fixes the most recent
one, which is cheap before a push and expensive after a merge.

Keep the trailers:

```
Co-Authored-By: Claude <noreply@anthropic.com>
Claude-Session: <session url>
```

**Subject lines follow Conventional Commits:** `<type>[optional scope]: <description>`

| type | use |
|---|---|
| `feat` | a new feature (MINOR in SemVer) |
| `fix` | a bug fix (PATCH in SemVer) |
| `docs` | documentation only |
| `style` | formatting that does not change meaning |
| `refactor` | neither fixes a bug nor adds a feature |
| `perf` | performance |
| `test` | adding or updating tests |
| `build` / `ci` / `chore` | build system, CI config, maintenance |

The types map onto SemVer releases, so the prefix carries meaning and is not
decoration. Scope is the module or surface: `feat(gp):`, `docs(pricing):`,
`fix(widening):`. Keep the subject under about 72 characters and in the
imperative.

Examples from this repository's own history, as they should have been written:

```
feat(gp): add Tanimoto-kernel Gaussian process as a model family
fix(widening): derive detectability from the measurement, not a constant
docs(featurisation): report that fewer features prices worse
```

**Keep the long body.** The subject line changes shape; the explanatory
paragraphs stay. Say what the commit does, why, and what was surprising or
wrong along the way — including bugs the work surfaced and predictions it
falsified. Those bodies are how this project's reasoning is recorded.

**One focused commit per piece of work**, not one commit at the end. A module
and its tests belong together; a results document belongs in its own commit
from the code that produced the results.

Never put a model identifier (`claude-opus-5`, `Opus`, `Sonnet`) in a commit
message, PR body, code comment or any other file in the repository. The
`Co-Authored-By` trailer above is the exception and is written exactly as shown.

## Branches and pull requests

Work on a branch, never on `main`. Never force-push `main`, and never rewrite
history on a branch that has been merged or that someone else may have pulled.
Nicole holds every merge; do not merge your own pull request.

Nothing under `.github/` can be written or pushed from a Claude session — the
credential has no `workflow` permission. Those changes have to be made by hand.

## Measurement work

This repository's credibility comes from negative results that could not have
been reinterpreted afterwards. Protect that.

- **Declare the expected outcome in the config or module docstring before the
  run**, and copy it into the output artifact. A prediction with a timestamp is
  the only evidence that the result was not reverse-engineered.
- **Never hard-code the conclusion of a measurement into its own reporting.**
  Derive it from the measured values. `aster/widening.py::reference_note` exists
  because an earlier version asserted a conclusion that the data then
  contradicted, and the assertion was printed beside the data that falsified it.
- **The unit of analysis is the independent biological target, not the replay
  case.** Seeds and starting sizes within a target are correlated draws. Report
  both counts where it matters, and label the per-case figure as not
  independent.
- **"We measured no difference" and "we could not have measured this
  difference" are different claims.** Keep them separate. An effect inside the
  measured detection floor is reported as not resolvable at this scale, never as
  equivalence and never as a null.
- **Exclude targets already used for development or evaluation**, by name and
  with the reason recorded, so the exclusion is auditable.
- **Do not retune a policy inside an evaluation run.** A policy that needs
  different weights is a different policy.
- Results documents go in `docs/` as `*_RESULTS.md` for a study outcome, or a
  topic name such as `docs/PRICING.md` for a measurement write-up. Planning
  documents keep their original arithmetic and gain a banner when the outcome
  contradicts it, rather than being quietly corrected.
- `artifacts/` is gitignored. Numbers that matter go into a document in `docs/`.

## Every build gets an explanation

Nicole's standing requirement: every build ships with a document that explains
what was made, the decisions taken and why, and the findings — written to
teach, in plain language, with diagrams or illustrations where they help. Not a
changelog. Define every technical term the first time it appears.

She pushes back on claims that sound too good. Lead with independent evidence
rather than Aster's own numbers, and state sample sizes and statistical power
unprompted.

## Verification before pushing

```
python -m pytest -q
cd apps/web && npm run build
```

Both must pass. Re-run only what failed while fixing it; run the whole suite
again before pushing.
