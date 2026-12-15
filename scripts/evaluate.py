"""Score committed predictions against ground truth regenerated from the seed.

    python -m scripts.evaluate --set holdout                    # v2's primary sealed set
    python -m scripts.evaluate --set test                       # the v1 sealed test
    python -m scripts.evaluate --set holdout --error-analysis   # + false merges / missed links
    python -m scripts.evaluate --set test --predictions predictions/v1/sealed_test_predictions.csv

No database and no training needed. If data/ is missing it is regenerated and checked
against data/MANIFEST.sha256 first.
"""

from __future__ import annotations

import argparse
import json

import pandas as pd

from scripts.generate_data import main as generate
from scripts.generate_data import manifest_matches
from scripts.predict import SETS
from src import config
from src.evaluation.analysis import apply_oracle_review, error_analysis
from src.evaluation.metrics import pairwise_scores
from src.evaluation.truth import load_truth
from src.resolution.resolve import ReviewItem

SHOWN = ("precision", "recall", "f1", "bcubed_f1", "entity_accuracy")


def rounded(s: dict) -> dict:
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in s.items()}


def score(path, set_name: str) -> dict:
    pred = pd.read_csv(path, dtype=str).set_index("record_id")["entity_id"]
    truth = load_truth()
    expected = truth.index[truth["partition"] == set_name]
    missing = set(expected) - set(pred.index)
    if missing:
        raise SystemExit(f"{path.name}: {len(missing)} {set_name} records have no prediction")
    return rounded(pairwise_scores(pred.loc[expected], truth.loc[expected, "person_id"]))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=sorted(SETS), default="holdout")
    ap.add_argument("--predictions")
    ap.add_argument("--error-analysis", action="store_true")
    args = ap.parse_args(argv)
    prefix = SETS[args.set]
    if not manifest_matches():
        if generate([]) != 0:
            raise SystemExit("could not regenerate data matching the manifest")

    if args.predictions:
        print(json.dumps(score(config.ROOT / args.predictions, args.set), indent=2))
        return

    files = {
        "final (batch + incremental late batch)": f"{prefix}_predictions.csv",
        "full batch rerun (comparison)": f"{prefix}_full_batch_predictions.csv",
        "rule baseline + connected components": f"{prefix}_baseline_predictions.csv",
    }
    results = {"set": args.set}
    for label, name in files.items():
        path = config.PREDICTIONS_DIR / name
        if path.exists():
            results[label] = score(path, args.set)
    truth = load_truth()
    ids = truth.index[truth["partition"] == args.set]
    t = truth.loc[ids, "person_id"]
    final = pd.read_csv(config.PREDICTIONS_DIR / files["final (batch + incremental late batch)"],
                        dtype=str).set_index("record_id")["entity_id"]
    rq = pd.read_csv(config.PREDICTIONS_DIR / f"{prefix}_review_queue.csv", dtype={"score": float})
    reviews = [ReviewItem(r.record_a, r.record_b, r.score, r.reason) for r in rq.itertuples()]
    oracle = apply_oracle_review(final.to_dict(), reviews, t)
    results["final + oracle reviewer on the review queue"] = rounded(pairwise_scores(pd.Series(oracle), t))
    rq["true_match"] = (rq["record_a"].map(t).values == rq["record_b"].map(t).values)
    results["review_queue"] = {
        "items": int(len(rq)), "share_of_records": round(len(rq) / len(ids), 4),
        "true_match_share": round(float(rq["true_match"].mean()), 4) if len(rq) else None,
        "by_reason": rq.groupby("reason")["true_match"].agg(["size", "mean"]).round(3).to_dict("index")}

    if args.error_analysis:
        from src.models.lgbm import Scorer
        from src.normalization.load import load_normalized
        from src.pipeline import run_batch
        recs = load_normalized({args.set})
        rerun = run_batch(recs, Scorer.load())  # scores for cause attribution (same committed model)
        results["error_analysis"] = error_analysis(
            recs, final.to_dict(), t, rerun.pairs, reviews, Scorer.load().t_merge,
            truth.loc[ids, "noise_tags"])

    out = config.REPORTS_DIR / f"{prefix}_results.json"
    out.write_text(json.dumps(results, indent=2, default=str) + "\n")
    print(f"{args.set}: {len(ids)} records, {t.nunique()} people")
    print(f"{'system':46s} {'P':>7s} {'R':>7s} {'F1':>7s} {'B3-F1':>7s} {'EntAcc':>7s}")
    for label, r in results.items():
        if isinstance(r, dict) and "f1" in r:
            print(f"{label:46s} " + " ".join(f"{r[k]:7.4f}" for k in SHOWN))
    rqs = results["review_queue"]
    print(f"review queue: {rqs['items']} items ({rqs['share_of_records']:.1%} of records), "
          f"{(rqs['true_match_share'] or 0):.1%} true matches")
    print(f"wrote {out.relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
