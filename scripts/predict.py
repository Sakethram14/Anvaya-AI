"""Produce entity ids for a SEALED set. Run once per set, at pipeline lock.

    python -m scripts.predict --set holdout   # v2's primary sealed set (fresh, never evaluated)
    python -m scripts.predict --set test      # the v1 sealed test (seen by v1 error analysis)

Final system: batch pipeline on the base records, then the late batch (newest 10%)
linked one record at a time through the incremental resolver. Also writes the rule
baseline and a full-batch rerun for comparison. Reads no ground truth.
"""

from __future__ import annotations

import argparse
import json

import pandas as pd

from src import config
from src.evaluation.runs import batch_then_incremental, full_batch
from src.models.lgbm import Scorer
from src.normalization.load import load_normalized
from src.pipeline import run_rule_baseline

SETS = {"holdout": "holdout_v2", "test": "sealed_test"}


def write_assignments(entity_of: dict[str, str], name: str):
    df = pd.DataFrame(sorted(entity_of.items()), columns=["record_id", "entity_id"])
    df.to_csv(config.PREDICTIONS_DIR / name, index=False, lineterminator="\n")
    return len(df)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=sorted(SETS), required=True)
    args = ap.parse_args(argv)
    prefix = SETS[args.set]
    config.PREDICTIONS_DIR.mkdir(exist_ok=True)
    scorer = Scorer.load()
    records = load_normalized({args.set})

    final = batch_then_incremental(records, scorer)
    n = write_assignments(final["entity_of"], f"{prefix}_predictions.csv")
    reviews = pd.DataFrame([vars(r) for r in final["reviews"]],
                           columns=["record_a", "record_b", "score", "reason"])
    reviews.to_csv(config.PREDICTIONS_DIR / f"{prefix}_review_queue.csv", index=False,
                   lineterminator="\n")

    full, full_s = full_batch(records, scorer)
    write_assignments(full.entity_of, f"{prefix}_full_batch_predictions.csv")
    baseline, _ = run_rule_baseline(records)
    write_assignments(baseline, f"{prefix}_baseline_predictions.csv")

    run = {
        "set": args.set, "model_version": scorer.version, "t_merge": scorer.t_merge,
        "t_review": scorer.t_review, "records": n, "base_records": final["base_records"],
        "late_records": final["late_records"],
        "batch_seconds": round(final["batch_seconds"], 2),
        "incremental_seconds": round(final["incremental_seconds"], 2),
        "incremental_ms_per_record": round(1000 * final["incremental_seconds"]
                                           / max(1, final["late_records"]), 2),
        "full_rerun_seconds": round(full_s, 2),
        "late_actions": pd.Series([d.action for d in final["decisions"]]).value_counts().to_dict(),
        "review_queue": len(reviews),
        "review_queue_share": round(len(reviews) / max(1, n), 4),
        "blocking": final["batch"].blocking_stats,
    }
    (config.REPORTS_DIR / f"{prefix}_run.json").write_text(json.dumps(run, indent=2) + "\n")
    print(json.dumps(run, indent=2))


if __name__ == "__main__":
    main()
