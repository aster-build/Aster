"""Run the widened selection-policy comparison declared in configs/widening-v1.json.

The point of this study is not to find a winner. docs/EVALUATION_WIDENING.md
worked out before any of it ran that 20 independent targets takes Aster's
detection floor only from about 2.96 to about 2.0 compounds per 40-assay batch,
while the effect worth detecting — the diversity penalty's +0.83 from
reliability-v1 — would need roughly 114 targets. So the expected outcome is that
no policy clears the bar *and* that the study cannot rule out a real effect of
the size already observed. Both halves get reported, and the second is not a
null.

What this run does add is a **measured** floor in place of an extrapolated one,
computed two ways:

- per case, treating all 252 replays as independent, which they are not;
- clustered by target, averaging within a target first and treating the 20
  targets as the unit, which is the honest number.

The gap between those two is the size of the mistake that counting cases instead
of targets would make. Reporting both is the point.

Policy weights come from reliability-v1 unchanged. The protocol forbids
retuning: a policy needing different weights is a different policy.

Run the pilot first, which is what the protocol requires:
    python -m aster.widening --tasks 3 --out artifacts/widening-pilot
Then the full study:
    python -m aster.widening --out artifacts/widening-v1
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .benchmark import prepare as prepare_benchmark
from .data import fingerprints, write_json
from .experiment import LabelOracle
from .reliability import score, simulate

# Two-sided 5% significance at 80% power: the detectable effect is this multiple
# of the standard error of the paired mean difference.
POWER_FACTOR = 1.96 + 0.8416


def settings_from(study: dict, data: dict) -> dict:
    return {"rounds": data["rounds"], "batch_size": data["batch_size"],
            "ridge_alpha": data["ridge_alpha"], "forest_trees": data["trees"],
            "bootstrap_members": 16, "cv_folds": 3,
            "nominal_interval_coverage": 0.8,
            "large_error_threshold_pki": 1.0,
            "hit_threshold_pki": data["hit_threshold"],
            "prediction_guard": [0.0, 14.0]}


def run_case(frame, x, case: dict, policies: list[dict], settings: dict) -> dict:
    """Every policy on one identical split, so differences are paired.

    `x` is the whole task's fingerprints, indexed by frame row, because that is
    what `score` indexes with. `simulate` instead works in positions within the
    working set, which is why it is handed the `x[working]` slice. Mixing those
    two index spaces is the one way to get this wrong, so they are named here.
    """
    working = case["initial"] + case["pool"]
    labels = frame.value.iloc[working].to_numpy(dtype=float)
    out = {}
    for policy in policies:
        oracle = LabelOracle(labels)
        # initial occupies the first support_size positions of working, since
        # working is initial followed by pool.
        result = simulate(x[working], x[case["audit"]], oracle,
                          np.arange(case["support_size"]), settings, case["seed"], policy)
        scored = score(frame, x, case, result, settings)
        final = scored["history"][-1]
        out[policy["id"]] = {"top_decile_found": final["top_decile_found"],
                             "audit_mae": final["audit_mae"],
                             "mean_batch_distance": final["mean_batch_distance"],
                             "novel_scaffolds": final["novel_scaffolds"],
                             "picks": settings["rounds"] * settings["batch_size"]}
    return out


def paired(rows: list[dict], policy: str, reference: str = "greedy") -> dict:
    """Paired difference against greedy, counted by case and by target."""
    per_case, by_target = [], {}
    for row in rows:
        if policy not in row["policies"] or reference not in row["policies"]:
            continue
        # Scaled to 40 picks so the number is comparable with every earlier study.
        picks = row["policies"][reference]["picks"]
        scale = 40 / picks
        difference = (row["policies"][policy]["top_decile_found"]
                      - row["policies"][reference]["top_decile_found"]) * scale
        per_case.append(difference)
        by_target.setdefault(row["target_id"], []).append(difference)
    if not per_case:
        return {"cases": 0}

    def interval(values: list[float], label: str) -> dict:
        values = np.asarray(values, dtype=float)
        n = len(values)
        mean = float(values.mean())
        if n < 2:
            return {"unit": label, "n": n, "mean_difference": mean}
        spread = float(values.std(ddof=1))
        error = spread / np.sqrt(n)
        return {"unit": label, "n": n, "mean_difference": mean, "sd": spread,
                "standard_error": float(error),
                "ci95_low": float(mean - 1.96 * error), "ci95_high": float(mean + 1.96 * error),
                "minimum_detectable_effect": float(POWER_FACTOR * error),
                "excludes_zero": bool(abs(mean) > 1.96 * error)}

    return {"cases": len(per_case), "targets": len(by_target),
            "by_case": interval(per_case, "replay case, NOT independent"),
            "by_target": interval([float(np.mean(v)) for v in by_target.values()],
                                  "target, the honest unit")}


def verdict(analysis: dict, bar: dict) -> dict:
    """Apply the bar that was fixed before the run, on the honest unit."""
    honest = analysis.get("by_target")
    if not honest or "minimum_detectable_effect" not in honest:
        return {"promoted": False, "reason": "Too few targets to judge."}
    mean = honest["mean_difference"]
    floor = honest["minimum_detectable_effect"]
    if mean >= bar["minimum_mean_difference"] and honest["excludes_zero"]:
        return {"promoted": True,
                "reason": f"Mean difference {mean:+.2f} clears the pre-declared "
                          f"{bar['minimum_mean_difference']:+.2f} and its interval excludes zero."}
    if abs(mean) < floor:
        return {"promoted": False, "resolvable": False,
                "reason": f"Mean difference {mean:+.2f} is inside the measured floor of "
                          f"{floor:.2f} compounds per 40 picks. NOT RESOLVABLE at this scale: "
                          f"this is not evidence the policy does nothing, and an effect the "
                          f"size reliability-v1 saw (+0.83) would be invisible here."}
    return {"promoted": False, "resolvable": True,
            "reason": f"Mean difference {mean:+.2f} is resolvable but below the pre-declared "
                      f"bar of {bar['minimum_mean_difference']:+.2f}."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, default=Path("configs/widening-v1.json"))
    parser.add_argument("--raw", type=Path, default=Path("data/moleculeace"))
    parser.add_argument("--prepared", type=Path, default=None)
    parser.add_argument("--tasks", type=int, default=0,
                        help="Pilot on the first N tasks in declared order; 0 runs all 21")
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()

    study = json.loads(arguments.study.read_text())
    data = json.loads(Path(study["data_config"]).read_text())
    if arguments.tasks:
        # First N in the declared lexicographic order, never chosen by outcome.
        data = {**data, "tasks": data["tasks"][:arguments.tasks]}
    settings = settings_from(study, data)
    policies = [{k: p[k] for k in ("id", "uncertainty_weight", "diversity_weight")}
                for p in study["policies"]]

    prepared = arguments.prepared or (arguments.out.parent / (arguments.out.name + "-prepared"))
    config_file = arguments.out.parent / (arguments.out.name + "-data.json")
    arguments.out.parent.mkdir(parents=True, exist_ok=True)
    write_json(config_file, data)
    prepare_benchmark(config_file, arguments.raw, prepared)
    plan = json.loads((prepared / "plan.json").read_text())

    import pandas as pd
    frames, features = {}, {}
    for task in data["tasks"]:
        frames[task["id"]] = pd.read_csv(prepared / f"{task['id']}.csv")
        features[task["id"]] = fingerprints(frames[task["id"]].smiles.tolist())

    rows = []
    for index, case in enumerate(plan["cases"], 1):
        frame = frames[case["task"]]
        outcome = run_case(frame, features[case["task"]], case, policies, settings)
        rows.append({"case": case["id"], "task": case["task"],
                     "target_id": case["task"].split("_")[0],
                     "protocol": case["protocol"], "seed": case["seed"],
                     "support_size": case["support_size"], "policies": outcome})
        print(f"[{index}/{len(plan['cases'])}] {case['id']:46s} "
              + "  ".join(f"{k}={v['top_decile_found']:3d}" for k, v in outcome.items()), flush=True)

    analyses = {p["id"]: paired(rows, p["id"]) for p in policies if p["id"] != "greedy"}
    verdicts = {name: verdict(a, study["promotion_bar"]) for name, a in analyses.items()}

    arguments.out.mkdir(parents=True, exist_ok=True)
    write_json(arguments.out / "cases.json", rows)
    write_json(arguments.out / "results.json", {
        "study": study["version"], "question": study["question"],
        "expected_outcome": study["expected_outcome"],
        "promotion_bar": study["promotion_bar"],
        "independence_warning": study["independence_warning"],
        "tasks": [t["id"] for t in data["tasks"]], "cases": len(rows),
        "targets": len({r["target_id"] for r in rows}),
        "analyses": analyses, "verdicts": verdicts,
        "power_note": "The minimum detectable effect is POWER_FACTOR x standard error, "
                      "for a two-sided 5% test at 80% power, on a normal approximation. "
                      "Read the by_target figure; by_case treats correlated replays as "
                      "independent and reports a floor that is too good.",
    })

    print(f"\n{len(rows)} cases over {len({r['target_id'] for r in rows})} targets\n")
    print(f"{'policy':18s} {'by case':>22s} {'by target (honest)':>24s}  verdict")
    for name, analysis in analyses.items():
        case_part = target_part = "n/a"
        if analysis.get("cases"):
            c, t = analysis["by_case"], analysis["by_target"]
            case_part = f"{c['mean_difference']:+.2f} (mde {c.get('minimum_detectable_effect', float('nan')):.2f})"
            target_part = f"{t['mean_difference']:+.2f} (mde {t.get('minimum_detectable_effect', float('nan')):.2f})"
        state = "PROMOTED" if verdicts[name]["promoted"] else (
            "not resolvable" if verdicts[name].get("resolvable") is False else "below bar")
        print(f"{name:18s} {case_part:>22s} {target_part:>24s}  {state}")
    print()
    for name, result in verdicts.items():
        print(f"{name}: {result['reason']}")


if __name__ == "__main__":
    main()
