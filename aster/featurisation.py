"""Do twelve whole-molecule properties price a compound better than 2048 bits?

`docs/PRICING.md` measured the problem: at 32 measured compounds, Morgan
fingerprints plus ridge beat a no-chemistry predictor by 14%, and a better
model family bought nothing at that size. The diagnosis there was that 32
examples cannot pin down which of 2048 sparse features matter.

If that diagnosis is right, the fix to try is not a better model but a smaller
description. `aster.descriptors` offers twelve dense properties — size,
lipophilicity, polar surface area, hydrogen bonding, flexibility, aromaticity,
complexity — every one of which has a real value for every compound. Twelve
numbers might be estimable from 32 examples where 2048 are not.

Four arms, identical splits, so every difference is the description and nothing
else:

- `morgan` — 2048 bits. The incumbent, and the control.
- `descriptors` — the twelve properties.
- `morgan_descriptors` — both, concatenated.
- `size_only` — molecular weight and heavy-atom count. **This arm is the point.**

Why `size_only` is the point. Across a chemically diverse pool, bigger
molecules tend to bind more tightly. A model given nothing but size can
therefore look respectable while knowing no chemistry: one published 15-PGDH
analysis found heavy-atom count alone reached Spearman 0.55 where a
structure-based affinity model reached 0.31. So if `descriptors` scores no
better than `size_only`, its gain is a size trend and not chemistry, and it will
not help a chemist choose between two compounds of similar size — which is the
choice they actually face. Without this arm a descriptor win would be
uninterpretable.

Both error and ranking are reported, because Aster uses the ranking and sells
the number. A description can improve one without the other.

Declared before running:

1. `descriptors` beats `morgan` on error at 32 and 64 compounds, by a small
   margin — enough to see, not enough to make the number trustworthy. The
   no-chemistry ratio is expected to stay above 0.75 at 32 in every arm.
2. `morgan` overtakes `descriptors` by 256 compounds, because 2048 features
   keep paying once there is data to fit them and twelve saturate early.
3. `morgan_descriptors` is at least as good as the better of the two at every
   size, since ridge can down-weight whichever block is less useful.
4. `size_only` captures a substantial share of whatever `descriptors` achieves.
   If the two are within noise of each other, finding 1 is a size effect and
   must be reported as such rather than as a chemistry result.
5. On ranking, `morgan` is expected to hold up better than on error, since
   ranking is the job it already does well.

Run: python -m aster.featurisation --out artifacts/featurisation-v1
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .benchmark import load_task
from .data import fingerprints, write_json
from .descriptors import NAMES, SIZE_ONLY, describe, joined
from .heads import StableRidge
from .pricing import SIZES, spearman

ARMS = ("morgan", "descriptors", "morgan_descriptors", "size_only")

# Matches docs/PRICING.md so the morgan arm here reproduces the figure there.
RIDGE_ALPHA = 10


def features(structures: list[str], arm: str) -> np.ndarray:
    """One arm's description of a list of structures.

    Returned unscaled: StableRidge("standard", ...) fits its scaler on the
    training rows only, and scaling here would leak the held-out distribution.
    """
    if arm not in ARMS:
        raise ValueError(f"Unknown arm {arm!r}; expected one of {list(ARMS)}")
    morgan = fingerprints(structures)
    if arm == "morgan":
        return morgan.astype(np.float64)
    if arm == "descriptors":
        return describe(structures)
    if arm == "size_only":
        return describe(structures, SIZE_ONLY)
    return joined(structures, morgan)


def one_case(frame, size: int, seed: int) -> dict:
    """Every arm on one identical split, so the differences are paired."""
    rng = np.random.default_rng(np.random.SeedSequence([seed, size, 101]))
    train_rows = np.flatnonzero(frame.published_split.eq("train"))
    held_rows = np.flatnonzero(frame.published_split.eq("test"))
    if len(train_rows) < size or len(held_rows) < 20:
        return {"size": size, "seed": seed, "skipped": "insufficient rows at this size"}
    # Same SeedSequence as aster.pricing, so the morgan arm sits on the exact
    # splits that produced the figures in docs/PRICING.md.
    chosen = rng.choice(train_rows, size, replace=False)
    train_smiles = frame.smiles.iloc[chosen].tolist()
    held_smiles = frame.smiles.iloc[held_rows].tolist()
    y_train = frame.value.iloc[chosen].to_numpy(dtype=float)
    y_held = frame.value.iloc[held_rows].to_numpy(dtype=float)

    # The floor every arm is measured against: ignore the molecule, predict the
    # mean of what has been measured.
    floor_error = np.abs(float(np.mean(y_train)) - y_held)

    arms = {}
    for arm in ARMS:
        x_train = features(train_smiles, arm)
        x_held = features(held_smiles, arm)
        predicted = StableRidge("standard", RIDGE_ALPHA).fit(x_train, y_train).predict(x_held)
        error = np.abs(predicted - y_held)
        arms[arm] = {
            "columns": int(x_train.shape[1]),
            "mae": float(error.mean()),
            "normalised_mae": float(error.mean() / np.std(y_held)),
            "beats_mean_ratio": float(error.mean() / floor_error.mean()),
            "spearman": spearman(predicted, y_held),
        }
    return {"size": size, "seed": seed, "held_out": int(len(y_held)),
            "mean_predictor_mae": float(floor_error.mean()), "arms": arms}


def summarise(rows: list[dict]) -> list[dict]:
    done = [r for r in rows if "skipped" not in r]
    summary = []
    for size in sorted({r["size"] for r in done}):
        at = [r for r in done if r["size"] == size]
        entry: dict = {"size": size, "cases": len(at)}
        for arm in ARMS:
            for metric in ("beats_mean_ratio", "normalised_mae", "spearman"):
                values = [r["arms"][arm][metric] for r in at
                          if arm in r["arms"] and r["arms"][arm][metric] is not None]
                entry[f"{arm}.{metric}"] = float(np.mean(values)) if values else None
        summary.append(entry)
    return summary


def paired_against_morgan(rows: list[dict], arm: str, size: int | None = None) -> dict:
    """Per-case difference from the morgan arm, with an interval.

    Paired within case, because every arm saw the identical split. Negative
    means the arm made a smaller error than morgan did.
    """
    done = [r for r in rows if "skipped" not in r
            and (size is None or r["size"] == size)
            and arm in r.get("arms", {}) and "morgan" in r.get("arms", {})]
    differences = np.array([r["arms"][arm]["beats_mean_ratio"]
                            - r["arms"]["morgan"]["beats_mean_ratio"] for r in done])
    if len(differences) < 2:
        return {"arm": arm, "n": len(differences)}
    mean = float(differences.mean())
    error = float(differences.std(ddof=1) / np.sqrt(len(differences)))
    return {"arm": arm, "n": len(differences), "mean_difference": mean,
            "standard_error": error,
            "ci95_low": mean - 1.96 * error, "ci95_high": mean + 1.96 * error,
            "better_than_morgan": bool(mean < 0 and abs(mean) > 1.96 * error)}


def chart(summary: list[dict], path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    sizes = [s["size"] for s in summary]
    figure, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    styles = {"morgan": ("o-", "2048 Morgan bits"),
              "descriptors": ("s-", "12 properties"),
              "morgan_descriptors": ("^-", "both"),
              "size_only": ("x--", "size only (control)")}

    axes[0].axhline(1.0, color="0.6", linestyle="--", linewidth=1)
    for arm, (style, label) in styles.items():
        axes[0].plot(sizes, [s[f"{arm}.beats_mean_ratio"] for s in summary], style, label=label)
    axes[0].set_title("Error against the no-chemistry floor")
    axes[0].set_ylabel("model MAE / mean-predictor MAE")
    axes[0].annotate("below 1 = beats predicting the training mean", (0.03, 0.04),
                     xycoords="axes fraction", fontsize=8, color="0.35")

    for arm, (style, label) in styles.items():
        axes[1].plot(sizes, [s[f"{arm}.spearman"] for s in summary], style, label=label)
    axes[1].set_title("Ranking quality on the held-out set")
    axes[1].set_ylabel("Spearman correlation with truth")

    for axis in axes:
        axis.set_xlabel("measured compounds used for training")
        axis.set_xscale("log", base=2)
        axis.set_xticks(sizes)
        axis.set_xticklabels([str(s) for s in sizes])
        axis.legend(fontsize=8)
    figure.suptitle("Does a smaller description price better at small sizes? "
                    "Mean over tasks and seeds; identical splits per arm", fontsize=11)
    figure.tight_layout()
    figure.savefig(path, dpi=150)
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feasibility", type=Path,
                        default=Path("artifacts/widening-feasibility/feasibility.json"))
    parser.add_argument("--raw", type=Path, default=Path("data/moleculeace"))
    parser.add_argument("--tasks", type=int, default=3,
                        help="How many fresh tasks to use, largest first")
    parser.add_argument("--seeds", type=int, default=5)
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()

    catalogue = json.loads(arguments.feasibility.read_text())
    inspected = set(catalogue["excluded_as_inspected"])
    # The same three tasks docs/PRICING.md used, by the same size-only rule, so
    # the morgan arm is directly comparable with the figures recorded there.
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
                          + "  ".join(f"{a}={case['arms'][a]['beats_mean_ratio']:.3f}"
                                      for a in ARMS), flush=True)

    summary = summarise(rows)
    comparisons = {arm: {"overall": paired_against_morgan(rows, arm),
                         "by_size": {str(s): paired_against_morgan(rows, arm, s)
                                     for s in SIZES}}
                   for arm in ARMS if arm != "morgan"}

    arguments.out.mkdir(parents=True, exist_ok=True)
    write_json(arguments.out / "cases.json", rows)
    write_json(arguments.out / "summary.json", {
        "question": "Do twelve whole-molecule properties price a compound better than "
                    "2048 substructure bits at the sizes Aster operates at?",
        "declared_before_running": [
            "descriptors beats morgan on error at 32 and 64, by a small margin; the "
            "no-chemistry ratio stays above 0.75 at 32 in every arm.",
            "morgan overtakes descriptors by 256, because 2048 features keep paying "
            "once there is data to fit them and twelve saturate early.",
            "morgan_descriptors is at least as good as the better of the two at every size.",
            "size_only captures a substantial share of whatever descriptors achieves; if "
            "the two are within noise, any descriptor gain is a size effect and must be "
            "reported as such rather than as a chemistry result.",
            "On ranking, morgan holds up better than it does on error.",
        ],
        "arms": {"morgan": "2048 Morgan bits, radius 2, the incumbent and the control",
                 "descriptors": f"the {len(NAMES)} properties in aster.descriptors",
                 "morgan_descriptors": "both blocks concatenated",
                 "size_only": "molecular weight and heavy-atom count; the control that "
                              "catches a size trend masquerading as chemistry"},
        "descriptor_names": list(NAMES),
        "tasks": [d["dataset"] for d in fresh], "sizes": list(SIZES),
        "seeds": arguments.seeds, "ridge_alpha": RIDGE_ALPHA,
        "pairing": "Every arm sees the identical split, so differences from morgan are "
                   "paired per case.",
        "limits": "Three tasks, the published split rather than a time split, and "
                  "correlated seeds within a task. The paired arm comparison is the "
                  "claim; absolute levels are not.",
        "by_size": summary, "paired_against_morgan": comparisons})
    chart(summary, arguments.out / "featurisation.png")

    print(f"\n{'size':>5s}  " + "  ".join(f"{a:>18s}" for a in ARMS))
    for s in summary:
        print(f"{s['size']:5d}  "
              + "  ".join(f"{s[f'{a}.beats_mean_ratio']:18.3f}" for a in ARMS))
    print(f"\n{'size':>5s}  " + "  ".join(f"{a + ' rho':>18s}" for a in ARMS))
    for s in summary:
        print(f"{s['size']:5d}  "
              + "  ".join(f"{s[f'{a}.spearman']:18.3f}" for a in ARMS))
    print("\nPaired difference from morgan (negative = smaller error than morgan):")
    for arm, result in comparisons.items():
        overall = result["overall"]
        print(f"  {arm:20s} {overall['mean_difference']:+.4f} "
              f"[{overall['ci95_low']:+.4f}, {overall['ci95_high']:+.4f}]"
              + ("  BETTER" if overall["better_than_morgan"] else ""))


if __name__ == "__main__":
    main()
