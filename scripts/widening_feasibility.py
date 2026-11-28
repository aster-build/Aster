"""How many fresh MoleculeACE targets could widen Aster's evaluation, and by how much?

The detection-floor problem: `docs/MODEL_BRACKET.md` priced the batch-selection
comparison at 54 cases and a minimum detectable effect of 2.96 compounds per
40-assay batch, and recorded that resolving one extra compound would take roughly
468 cases. Every acquisition-policy effect Aster has measured is smaller than
2.96, so the evaluation cannot currently tell a real small gain from nothing.

This script answers the gating question before any replay is run: how many
targets are actually available, how many are still uninspected, and what the
arithmetic says that buys. It downloads nothing but the benchmark index, pins
every file by sha256 at the revision Aster already uses, and writes a report.

Run: python -m scripts.widening_feasibility --out artifacts/widening-feasibility
"""
from __future__ import annotations

import argparse
import hashlib
import json
import urllib.error
from pathlib import Path
from urllib.request import urlopen

# The revision already pinned in configs/broader-v1.json. Keeping it identical
# means the three tasks Aster has already replayed are byte-for-byte the same
# files here, so old and new numbers remain comparable.
SOURCE_REVISION = "7e6de0bd2968c56589c580f2a397f01c531ede26"
BASE = ("https://raw.githubusercontent.com/molML/MoleculeACE/"
        f"{SOURCE_REVISION}/MoleculeACE/Data/benchmark_data")

# The 30 benchmark files of MoleculeACE 3.0.0. Enumerated from the published
# package rather than guessed; the loader below verifies each one exists at the
# pinned revision and records its digest, so a wrong name fails loudly.
DATASETS = [
    "CHEMBL1862_Ki", "CHEMBL1871_Ki", "CHEMBL2034_Ki", "CHEMBL2047_EC50",
    "CHEMBL204_Ki", "CHEMBL2147_Ki", "CHEMBL214_Ki", "CHEMBL218_EC50",
    "CHEMBL219_Ki", "CHEMBL228_Ki", "CHEMBL231_Ki", "CHEMBL233_Ki",
    "CHEMBL234_Ki", "CHEMBL235_EC50", "CHEMBL236_Ki", "CHEMBL237_EC50",
    "CHEMBL237_Ki", "CHEMBL238_Ki", "CHEMBL239_EC50", "CHEMBL244_Ki",
    "CHEMBL262_Ki", "CHEMBL264_Ki", "CHEMBL2835_Ki", "CHEMBL287_Ki",
    "CHEMBL2971_Ki", "CHEMBL3979_EC50", "CHEMBL4005_Ki", "CHEMBL4203_Ki",
    "CHEMBL4616_EC50", "CHEMBL4792_Ki",
]

# Targets Aster has already looked at. These are burned as blind tests:
# docs/RELIABILITY_RESULTS.md states the fresh targets of that milestone "are now
# inspected and cannot be called blind tests of subsequent changes", and the same
# reasoning applies to anything used for development or model selection.
INSPECTED = {
    "CHEMBL1862": "broader-v1 development task",
    "CHEMBL1871": "broader-v1 evaluation task",
    "CHEMBL2034": "broader-v1 evaluation task",
    "CHEMBL238": "reliability-v1 fresh target, and the dashboard's public replay",
    "CHEMBL287": "reliability-v1 fresh target",
    "CHEMBL4005": "reliability-v1 fresh target",
    "CHEMBL214": "stability-v1 task",
    "CHEMBL262": "stability-v1 task",
    "CHEMBL4203": "stability-v1 task",
}

# From docs/MODEL_BRACKET.md, which priced these before its run.
BRACKET_CASES = 54
BRACKET_MDE_HITS = 2.96
BRACKET_UNITS = 9  # 9 ExpansionRx endpoints x 6 splits = 54 cases
CASES_FOR_ONE_COMPOUND = 468

# Smallest dataset Aster's replay protocol can use: the largest starting set
# plus five rounds of eight plus an audit set, with headroom for the 20/60/20
# scaffold allocation to leave a usable pool in every partition.
MIN_ROWS = 300


def fetch(name: str, raw: Path) -> bytes:
    raw.mkdir(parents=True, exist_ok=True)
    path = raw / f"{name}.csv"
    if path.exists():
        return path.read_bytes()
    with urlopen(f"{BASE}/{name}.csv", timeout=60) as response:
        payload = response.read()
    path.write_bytes(payload)
    return payload


def measure(name: str, payload: bytes) -> dict:
    lines = payload.decode().splitlines()
    header = lines[0].split(",")
    return {
        "dataset": name,
        "target_id": name.split("_")[0],
        "endpoint": name.split("_")[1],
        "rows": len(lines) - 1,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "columns": header,
    }


def detectable(units: int) -> float:
    """Minimum detectable effect if precision scales as the square root of the
    number of INDEPENDENT units.

    The independent unit is a target, not a case: replays of one target under
    different seeds are correlated draws, so extra seeds tighten the interval
    around a number that still describes one target. This is the same warning
    docs/RELIABILITY_RESULTS.md gives about its own 252 replays.

    This is arithmetic, not a power calculation. It assumes the per-target
    spread of the hits metric on MoleculeACE-style potency tasks matches what the
    bracket saw on ExpansionRx ADMET endpoints, which is unverified: different
    data, different endpoint type. Treat it as an order of magnitude and replace
    it with a measured minimum detectable effect once a pilot has run.
    """
    return BRACKET_MDE_HITS * (BRACKET_UNITS / units) ** 0.5


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=Path("data/moleculeace"))
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()

    measured, unreachable = [], []
    for name in DATASETS:
        try:
            measured.append(measure(name, fetch(name, arguments.raw)))
        except (urllib.error.URLError, OSError) as error:
            unreachable.append({"dataset": name, "error": str(error)})

    eligible = [m for m in measured if m["rows"] >= MIN_ROWS]
    too_small = [m for m in measured if m["rows"] < MIN_ROWS]
    fresh = [m for m in eligible if m["target_id"] not in INSPECTED]
    burned = [m for m in eligible if m["target_id"] in INSPECTED]
    fresh_targets = sorted({m["target_id"] for m in fresh})

    report = {
        "source": {"repository": "molML/MoleculeACE", "revision": SOURCE_REVISION,
                   "base_url": BASE,
                   "licence": "MoleculeACE code is MIT; the underlying ChEMBL "
                              "measurements keep their own attribution and "
                              "ShareAlike terms. Do not infer data terms from the "
                              "code licence."},
        "counts": {
            "datasets_listed": len(DATASETS),
            "datasets_reachable": len(measured),
            "distinct_targets": len({m["target_id"] for m in measured}),
            "eligible_by_size": len(eligible),
            "too_small": len(too_small),
            "already_inspected": len(burned),
            "fresh_datasets": len(fresh),
            "fresh_targets": len(fresh_targets),
            "total_measurements": sum(m["rows"] for m in measured),
        },
        "minimum_dataset_rows": MIN_ROWS,
        "fresh_targets": fresh_targets,
        "excluded_as_inspected": {m["target_id"]: INSPECTED[m["target_id"]] for m in burned},
        "arithmetic": {
            "bracket_cases": BRACKET_CASES,
            "bracket_independent_units": BRACKET_UNITS,
            "bracket_mde_hits": BRACKET_MDE_HITS,
            "cases_for_one_compound_published": CASES_FOR_ONE_COMPOUND,
            "estimated_mde_at_fresh_targets": round(detectable(len(fresh_targets)), 2)
            if fresh_targets else None,
            "independent_units_for_mde_1.0": round(BRACKET_UNITS * BRACKET_MDE_HITS ** 2, 0),
            "assumption": "Precision scales as sqrt(independent targets), and the "
                          "per-target spread of the hits metric on these potency "
                          "tasks resembles what the bracket measured on ExpansionRx "
                          "ADMET endpoints. The second half is UNVERIFIED and is "
                          "what a pilot replaces.",
        },
        "datasets": sorted(measured, key=lambda m: m["dataset"]),
        "unreachable": unreachable,
        "too_small_datasets": [m["dataset"] for m in too_small],
    }

    arguments.out.mkdir(parents=True, exist_ok=True)
    (arguments.out / "feasibility.json").write_text(json.dumps(report, indent=2) + "\n")

    counts = report["counts"]
    print(f"reachable        {counts['datasets_reachable']}/{len(DATASETS)} datasets, "
          f"{counts['distinct_targets']} distinct targets, "
          f"{counts['total_measurements']} measurements")
    print(f"eligible by size {counts['eligible_by_size']} (>= {MIN_ROWS} rows); "
          f"{counts['too_small']} too small")
    print(f"already inspected {counts['already_inspected']} datasets")
    print(f"FRESH            {counts['fresh_datasets']} datasets, "
          f"{counts['fresh_targets']} targets")
    estimate = report["arithmetic"]["estimated_mde_at_fresh_targets"]
    print(f"floor now 2.96 -> about {estimate} at {counts['fresh_targets']} fresh targets "
          f"(needs about {report['arithmetic']['independent_units_for_mde_1.0']:.0f} for 1.0)")
    if unreachable:
        print(f"UNREACHABLE      {len(unreachable)}: {[u['dataset'] for u in unreachable]}")


if __name__ == "__main__":
    main()
