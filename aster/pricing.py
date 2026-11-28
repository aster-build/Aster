"""Is Aster's weak per-compound number a data shortage or a method limit?

Aster sorts well and prices badly. It ranks compounds usefully — greedy beats
random by +5.9 compounds per 40 assays under the temporal holdout — while on six
of nine endpoints in that same study its prediction failed to beat simply
predicting the mean of what it had already measured, and `docs/CONFORMAL.md`
measured a 90% interval barely narrower than wrapping the same recipe round a
model with no chemistry in it (1.77 against 1.81 pKi).

Those two facts are compatible: a model wrong by a similar amount on everything
keeps the ordering while getting every number wrong. But they leave one question
open, and it decides what to do about it. **Does pricing improve with more
measurements?** If the curves are still falling steeply at the largest training
size available, no choice of method fixes pricing at forty compounds, and the
answer is to stop promising a number. If they flatten early, the method is the
limit and a better model is worth building.

The same run answers a second question at no extra cost. Three candidate
uncertainty signals are scored head to head on whether they can tell which
predictions are about to be wrong:

- **bootstrap disagreement**, the incumbent, which `reliability-v1` measured at
  AUROC 0.477 for errors above 1 pKi, worse than chance;
- **chemical novelty**, Tanimoto distance to the nearest measured compound,
  which scored 0.610 in the same study;
- **the Tanimoto GP's posterior spread** (`aster.gp`), which has never been
  measured and whose whole argument is that it is a principled version of
  novelty.

Declared before running: the GP is expected to beat the bootstrap and to land
near novelty, because it is novelty with a likelihood attached. Beating novelty
by a wide margin would be a surprise and should be checked for leakage before
being believed.

Nothing here changes a pick. This is measurement.

Run: python -m aster.pricing --out artifacts/pricing-v1
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.metrics import roc_auc_score

from . import conformal
from .acquisition import ReliabilityModel, nearest_measured
from .benchmark import load_task
from .data import fingerprints, write_json
from .gp import TanimotoGP
from .heads import StableRidge

# Training sizes to walk. 32 is where Aster's campaigns start; 640 is as far as
# the smaller MoleculeACE training splits reach.
SIZES = (32, 64, 128, 256, 512)

# An error worth calling large, in log units. Taken from reliability-v1 so the
# AUROC numbers here are comparable with the 0.477 and 0.610 already recorded.
LARGE_ERROR = 1.0

RELIABILITY_SETTINGS = {"ridge_alpha": 10, "forest_trees": 200, "bootstrap_members": 16,
                        "cv_folds": 3, "nominal_interval_coverage": 0.8}


def spearman(a: np.ndarray, b: np.ndarray) -> float | None:
    """Rank correlation, without taking a SciPy dependency for one function."""
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    if len(a) < 3 or np.ptp(a) == 0 or np.ptp(b) == 0:
        return None
    ranks = [np.argsort(np.argsort(v)).astype(float) for v in (a, b)]
    centred = [r - r.mean() for r in ranks]
    denominator = np.sqrt((centred[0] ** 2).sum() * (centred[1] ** 2).sum())
    return float((centred[0] * centred[1]).sum() / denominator) if denominator else None


def discrimination(signal: np.ndarray, error: np.ndarray) -> dict:
    """Can this signal pick out the predictions that went badly wrong?"""
    large = error > LARGE_ERROR
    auroc = None
    if large.any() and not large.all():
        auroc = float(roc_auc_score(large, signal))
    return {"auroc_large_error": auroc, "spearman_with_error": spearman(signal, error),
            "large_errors": int(large.sum()), "evaluated": int(len(error))}


def one_case(frame, size: int, seed: int) -> dict:
    """One training size, one seed, on a fixed held-out set."""
    rng = np.random.default_rng(np.random.SeedSequence([seed, size, 101]))
    train_rows = np.flatnonzero(frame.published_split.eq("train"))
    held_rows = np.flatnonzero(frame.published_split.eq("test"))
    if len(train_rows) < size or len(held_rows) < 20:
        return {"size": size, "seed": seed, "skipped": "insufficient rows at this size"}
    # The held-out set is the published test split, identical at every size, so a
    # change across sizes is a change in what the model learned and not in what
    # it was asked.
    chosen = rng.choice(train_rows, size, replace=False)
    x_train = fingerprints(frame.smiles.iloc[chosen].tolist())
    y_train = frame.value.iloc[chosen].to_numpy(dtype=float)
    x_held = fingerprints(frame.smiles.iloc[held_rows].tolist())
    y_held = frame.value.iloc[held_rows].to_numpy(dtype=float)

    ridge = StableRidge("standard", 10).fit(x_train, y_train)
    predicted = ridge.predict(x_held)
    error = np.abs(predicted - y_held)
    # The floor every model must clear: predict the mean of what you measured.
    floor_error = np.abs(float(np.mean(y_train)) - y_held)

    seed_for_split = conformal.seed_from(f"pricing:{size}:{seed}")
    _, uncertainty = conformal.calibrate(x_train, y_train, seed=seed_for_split)
    half_width = uncertainty.get("half_width")
    floor_half_width = conformal.mean_predictor(y_train, seed_for_split)["half_width"]

    bootstrap = ReliabilityModel(RELIABILITY_SETTINGS, seed).fit(x_train, y_train)
    _, bootstrap_spread = bootstrap.predict(x_held)
    _, novelty = nearest_measured(x_held, x_train)
    gp = TanimotoGP(seed=seed).fit(x_train, y_train)
    gp_mean, gp_spread = gp.predict(x_held)

    return {
        "size": size, "seed": seed, "held_out": int(len(y_held)),
        "held_out_spread": float(np.std(y_held)),
        "ridge": {
            "mae": float(error.mean()),
            "normalised_mae": float(error.mean() / np.std(y_held)),
            "mean_predictor_mae": float(floor_error.mean()),
            # Below 1 means the model beat predicting the training mean.
            "beats_mean_ratio": float(error.mean() / floor_error.mean()),
        },
        "gp": {
            "mae": float(np.abs(gp_mean - y_held).mean()),
            "normalised_mae": float(np.abs(gp_mean - y_held).mean() / np.std(y_held)),
            "beats_mean_ratio": float(np.abs(gp_mean - y_held).mean() / floor_error.mean()),
            "fitted_noise": gp.noise_, "signal_variance": gp.signal_variance_,
        },
        "interval": {
            "half_width": half_width, "mean_predictor_half_width": floor_half_width,
            "ratio_to_mean_predictor": (half_width / floor_half_width)
            if half_width and floor_half_width else None,
            "width_over_data_spread": (2 * half_width / np.ptp(y_held))
            if half_width else None,
        },
        # Three uncertainty signals, same predictions, same errors.
        "discrimination": {
            "bootstrap_disagreement": discrimination(bootstrap_spread, error),
            "chemical_novelty": discrimination(novelty, error),
            "tanimoto_gp_spread": discrimination(gp_spread, np.abs(gp_mean - y_held)),
        },
    }


def summarise(rows: list[dict]) -> list[dict]:
    done = [r for r in rows if "skipped" not in r]
    summary = []
    for size in sorted({r["size"] for r in done}):
        at = [r for r in done if r["size"] == size]

        def mean_of(path):
            values = [v for v in (_dig(r, path) for r in at) if v is not None]
            return float(np.mean(values)) if values else None

        summary.append({
            "size": size, "cases": len(at),
            "normalised_mae": mean_of(("ridge", "normalised_mae")),
            "beats_mean_ratio": mean_of(("ridge", "beats_mean_ratio")),
            "gp_beats_mean_ratio": mean_of(("gp", "beats_mean_ratio")),
            "half_width": mean_of(("interval", "half_width")),
            "mean_predictor_half_width": mean_of(("interval", "mean_predictor_half_width")),
            "auroc_bootstrap": mean_of(("discrimination", "bootstrap_disagreement", "auroc_large_error")),
            "auroc_novelty": mean_of(("discrimination", "chemical_novelty", "auroc_large_error")),
            "auroc_gp": mean_of(("discrimination", "tanimoto_gp_spread", "auroc_large_error")),
        })
    return summary


def _dig(row: dict, path: tuple):
    value = row
    for key in path:
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return value


def chart(summary: list[dict], path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    sizes = [s["size"] for s in summary]
    figure, axes = plt.subplots(1, 3, figsize=(13, 4))

    axes[0].axhline(1.0, color="0.6", linestyle="--", linewidth=1)
    axes[0].plot(sizes, [s["beats_mean_ratio"] for s in summary], "o-", label="Morgan + ridge")
    axes[0].plot(sizes, [s["gp_beats_mean_ratio"] for s in summary], "s-", label="Tanimoto GP")
    axes[0].set_title("Error against the no-chemistry floor")
    axes[0].set_ylabel("model MAE / mean-predictor MAE")
    axes[0].annotate("below 1 = beats predicting the training mean", (0.03, 0.04),
                     xycoords="axes fraction", fontsize=8, color="0.35")
    axes[0].legend(fontsize=8)

    axes[1].plot(sizes, [s["half_width"] for s in summary], "o-", label="ridge interval")
    axes[1].plot(sizes, [s["mean_predictor_half_width"] for s in summary], "s--",
                 label="no-chemistry interval")
    axes[1].set_title("90% conformal half-width")
    axes[1].set_ylabel("log units")
    axes[1].legend(fontsize=8)

    axes[2].axhline(0.5, color="0.6", linestyle="--", linewidth=1)
    for key, marker, label in (("auroc_bootstrap", "o", "bootstrap disagreement"),
                               ("auroc_novelty", "s", "chemical novelty"),
                               ("auroc_gp", "^", "Tanimoto GP spread")):
        axes[2].plot(sizes, [s[key] for s in summary], marker=marker, linestyle="-", label=label)
    axes[2].set_title("Can it tell when it is wrong?")
    axes[2].set_ylabel(f"AUROC, errors > {LARGE_ERROR} log units")
    axes[2].annotate("0.5 = chance", (0.03, 0.04), xycoords="axes fraction",
                     fontsize=8, color="0.35")
    axes[2].legend(fontsize=8)

    for axis in axes:
        axis.set_xlabel("measured compounds used for training")
        axis.set_xscale("log", base=2)
        axis.set_xticks(sizes)
        axis.set_xticklabels([str(s) for s in sizes])
    figure.suptitle("Does pricing improve with more measurements? "
                    "Mean over tasks and seeds; held-out set fixed per task", fontsize=11)
    figure.tight_layout()
    figure.savefig(path, dpi=150)
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feasibility", type=Path,
                        default=Path("artifacts/widening-feasibility/feasibility.json"),
                        help="Report from scripts.widening_feasibility, for pinned digests")
    parser.add_argument("--raw", type=Path, default=Path("data/moleculeace"))
    parser.add_argument("--tasks", type=int, default=3,
                        help="How many fresh tasks to use, largest first")
    parser.add_argument("--seeds", type=int, default=5)
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()

    catalogue = json.loads(arguments.feasibility.read_text())
    inspected = set(catalogue["excluded_as_inspected"])
    # Largest first: the question is how far the curve goes, so the tasks with
    # the most training rows are the informative ones. This is a selection on
    # size alone, never on any outcome.
    fresh = sorted((d for d in catalogue["datasets"] if d["target_id"] not in inspected),
                   key=lambda d: -d["rows"])[:arguments.tasks]

    rows = []
    for dataset in fresh:
        frame, _ = load_task(arguments.raw / f"{dataset['dataset']}.csv",
                             {"id": dataset["dataset"], "sha256": dataset["sha256"]})
        for size in SIZES:
            for seed in range(arguments.seeds):
                case = one_case(frame, size, seed)
                rows.append({"task": dataset["dataset"], **case})
                if "skipped" not in case:
                    print(f"{dataset['dataset']:18s} n={size:4d} s={seed} "
                          f"beats_mean={case['ridge']['beats_mean_ratio']:.3f} "
                          f"half_width={case['interval']['half_width']}", flush=True)

    summary = summarise(rows)
    arguments.out.mkdir(parents=True, exist_ok=True)
    write_json(arguments.out / "cases.json", rows)
    write_json(arguments.out / "summary.json", {
        "question": "Does Aster's per-compound number improve with more measurements, "
                    "and which uncertainty signal best detects large errors?",
        "declared_before_running": "The GP should beat bootstrap disagreement (AUROC "
                                   "0.477 in reliability-v1) and land near chemical "
                                   "novelty (0.610), because it is novelty with a "
                                   "likelihood attached. Beating novelty widely would "
                                   "be a surprise worth checking for leakage.",
        "tasks": [d["dataset"] for d in fresh], "sizes": list(SIZES),
        "seeds": arguments.seeds, "large_error_threshold": LARGE_ERROR,
        "task_selection": "Fresh tasks ordered by row count, largest first. Size only; "
                          "no outcome entered the choice.",
        "limits": "Three tasks is not a sample of drug discovery, the held-out set is "
                  "the published split rather than a time split, and seeds within a "
                  "task are correlated. Read the direction of each curve, not its "
                  "absolute level.",
        "by_size": summary})
    chart(summary, arguments.out / "pricing.png")

    print("\nsize  beats_mean  half_width  no-chem  AUROC boot/novelty/GP")
    for s in summary:
        print(f"{s['size']:4d}  {s['beats_mean_ratio']:10.3f}  "
              f"{s['half_width']:10.3f}  {s['mean_predictor_half_width']:7.3f}  "
              f"{s['auroc_bootstrap']:.3f} / {s['auroc_novelty']:.3f} / {s['auroc_gp']:.3f}")


if __name__ == "__main__":
    main()
