"""Train the pairwise model on dev_train, tune thresholds on dev_val (never on test).

    python -m scripts.train

Writes models/lgbm_v2.{txt,json}, models/name_stats.json and reports/{level1_dev.json, threshold_sweep.csv,
review_threshold_sweep.csv, feature_importance.csv}.
"""

from __future__ import annotations

import json
import time

import numpy as np
import pandas as pd

from src import config
from src.blocking.candidates import passes_label
from src.evaluation.analysis import apply_oracle_review
from src.evaluation.metrics import blocking_recall, pair_classification_scores, pairwise_scores
from src.evaluation.truth import label_pairs, person_of
from src.features.name_stats import NameStats, set_default
from src.models.lgbm import Scorer, train
from src.models.rules import rule_decisions
from src.normalization.load import load_normalized
from src.pipeline import featurize, run_batch, run_rule_baseline

PRECISION_FLOOR = 0.99      # false merges are the dangerous error in healthcare
MAX_REVIEW_SHARE = 0.01     # review queue budget: at most 1% of records (v1: 1.5%)
BAND_PRECISION_FLOOR = 0.30 # a "score in review band" case must be a true match >= 30% of the
                            # time, or a reviewer's time is wasted (v1's band was 16% on test)
REFERENCE_PARTITIONS = {"history", "dev_train", "dev_val"}   # never test / holdout


def r4(d: dict) -> dict:
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in d.items()}


def main():
    t0 = time.time()
    config.REPORTS_DIR.mkdir(exist_ok=True)
    out_dir = config.DATA_DIR / "outputs"
    out_dir.mkdir(exist_ok=True)

    # name-frequency statistics from the reference corpus (label-free; sealed sets excluded)
    reference = load_normalized(REFERENCE_PARTITIONS)
    set_default(NameStats.build(reference.values()))
    del reference
    train_recs = load_normalized({"dev_train"})
    val_recs = load_normalized({"dev_val"})
    p_train, st_train = featurize(train_recs)
    p_val, st_val = featurize(val_recs)
    y_train, y_val = label_pairs(p_train), label_pairs(p_val)
    truth_val = person_of(list(val_recs))
    truth_train = person_of(list(train_recs))
    print(f"pairs: train {len(p_train)} (pos {y_train.mean():.3f}), val {len(p_val)}")

    # ---------------- Level 1: blocking + rule baseline on dev
    rule_val = rule_decisions(p_val)
    base_entities, _ = run_rule_baseline(val_recs, p_val)
    level1 = {
        "blocking_dev_train": r4({**st_train, **blocking_recall(p_train, truth_train)}),
        "blocking_dev_val": r4({**st_val, **blocking_recall(p_val, truth_val)}),
        "rule_pairs_dev_val": r4(pair_classification_scores(y_val, rule_val)),
        "rule_clusters_dev_val": r4(pairwise_scores(pd.Series(base_entities), truth_val)),
    }
    lvl1 = p_val[["a", "b"]].copy()
    lvl1["passes"] = p_val["passes"].map(passes_label)
    lvl1["rule_match"] = rule_val.values
    lvl1.to_csv(out_dir / "level1_candidates_dev_val.csv.gz", index=False)
    (config.REPORTS_DIR / "level1_dev.json").write_text(json.dumps(level1, indent=2) + "\n")
    print("level 1:", json.dumps(level1["rule_clusters_dev_val"]))

    # ---------------- Level 2: LightGBM
    booster = train(p_train, y_train, p_val, y_val)
    scorer = Scorer(booster)
    imp = pd.Series(booster.feature_importance("gain"), index=booster.feature_name())
    imp.sort_values(ascending=False).round(1).rename("gain").to_csv(
        config.REPORTS_DIR / "feature_importance.csv", index_label="feature")

    p_val_scored = p_val.copy()
    p_val_scored["score"] = scorer.score(p_val)
    sweep = []
    for t in np.round(np.arange(0.30, 0.99, 0.05), 2):
        res = run_batch(val_recs, scorer, t_merge=float(t), t_review=float(t), pairs=p_val)
        s = pairwise_scores(pd.Series(res.entity_of), truth_val)
        sweep.append({"t_merge": float(t), **r4({k: s[k] for k in ("precision", "recall", "f1")})})
    sweep = pd.DataFrame(sweep)
    sweep.to_csv(config.REPORTS_DIR / "threshold_sweep.csv", index=False)
    ok = sweep[sweep["precision"] >= PRECISION_FLOOR]
    t_merge = float(ok.sort_values(["f1", "t_merge"], ascending=[False, False]).iloc[0]["t_merge"])

    rsweep = []
    for tr in (0.05, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60):
        if tr >= t_merge:
            continue
        res = run_batch(val_recs, scorer, t_merge=t_merge, t_review=tr, pairs=p_val)
        oracle = apply_oracle_review(res.entity_of, res.reviews, truth_val)
        s = pairwise_scores(pd.Series(oracle), truth_val)
        band = [r for r in res.reviews if r.reason == "score in review band"]
        band_true = sum(truth_val[r.record_a] == truth_val[r.record_b] for r in band)
        rsweep.append({"t_review": tr, "queue": len(res.reviews),
                       "queue_share": round(len(res.reviews) / len(val_recs), 4),
                       "band_items": len(band),
                       "band_precision": round(band_true / len(band), 4) if band else None,
                       "oracle_f1": round(s["f1"], 4)})
    rsweep = pd.DataFrame(rsweep)
    rsweep.to_csv(config.REPORTS_DIR / "review_threshold_sweep.csv", index=False)
    ok_r = rsweep[(rsweep["queue_share"] <= MAX_REVIEW_SHARE)
                  & (rsweep["band_precision"].fillna(1.0) >= BAND_PRECISION_FLOOR)]
    if ok_r.empty:  # nothing meets both: fall back to the most selective threshold
        ok_r = rsweep.sort_values("t_review").tail(1)
    t_review = float(ok_r.sort_values(["oracle_f1", "t_review"], ascending=[False, False])
                     .iloc[0]["t_review"])

    final = run_batch(val_recs, scorer, t_merge=t_merge, t_review=t_review, pairs=p_val)
    s_final = pairwise_scores(pd.Series(final.entity_of), truth_val)
    scorer = Scorer(booster, t_merge=t_merge, t_review=t_review, meta={
        "trained_on": "dev_train", "thresholds_tuned_on": "dev_val",
        "best_iteration": booster.best_iteration,
        "precision_floor": PRECISION_FLOOR, "max_review_share": MAX_REVIEW_SHARE,
        "band_precision_floor": BAND_PRECISION_FLOOR,
        "dev_val": r4({k: s_final[k] for k in ("precision", "recall", "f1")}),
    })
    scorer.save()
    print(f"t_merge={t_merge} t_review={t_review} dev_val={scorer.meta['dev_val']}")
    print(f"done in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
