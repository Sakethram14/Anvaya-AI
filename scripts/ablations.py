"""Ablation study on dev_val (development data only; the sealed test is not touched).

    python -m scripts.ablations        -> reports/ablations_dev_val.json
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from src import config
from src.blocking.candidates import candidate_pairs
from src.blocking.keys import KEY_TYPES
from src.evaluation.analysis import apply_oracle_review, twin_separation
from src.evaluation.metrics import blocking_recall, pairwise_scores
from src.evaluation.runs import batch_then_incremental, full_batch
from src.evaluation.truth import label_pairs, person_of
from src.features.similarity import FEATURES
from src.models.lgbm import Scorer
from src.normalization.load import load_normalized
from src.pipeline import featurize, run_batch, run_rule_baseline


def prf(entity_of, truth):
    s = pairwise_scores(pd.Series(entity_of), truth)
    return {k: round(s[k], 4) for k in ("precision", "recall", "f1", "bcubed_f1", "entity_accuracy")}


def lr_scores(p_train, y_train, p_val):
    def prep(df):
        x = df[FEATURES].copy()
        miss = x.isna().astype(float).add_suffix("_missing")
        return pd.concat([x.fillna(0.0), miss], axis=1)
    model = LogisticRegression(max_iter=2000, C=1.0)
    model.fit(prep(p_train), y_train)
    return model.predict_proba(prep(p_val))[:, 1]


def main():
    scorer = Scorer.load()
    val = load_normalized({"dev_val"})
    truth = person_of(list(val))
    p_val, st = featurize(val)
    out = {"records": len(val), "t_merge": scorer.t_merge, "t_review": scorer.t_review}

    single, _ = candidate_pairs(val, passes=("phon_year",))
    v1_passes = tuple(k for k in KEY_TYPES if k not in ("init_surname", "email"))
    v1_style, _ = candidate_pairs(val, passes=v1_passes, refine=False, caps={k: 100 for k in KEY_TYPES})
    out["blocking"] = {
        "single_pass_phon_year": {"pairs": len(single), **{k: round(v, 4) for k, v in
                                  blocking_recall(single, truth).items() if k == "blocking_recall"}},
        "v1_six_passes_global_cap_100": {
            "pairs": len(v1_style),
            "blocking_recall": round(blocking_recall(v1_style, truth)["blocking_recall"], 4)},
        "multi_pass": {"pairs": len(p_val), "blocking_recall": round(blocking_recall(p_val, truth)
                                                                     ["blocking_recall"], 4),
                       "reduction_ratio": round(st["reduction_ratio"], 6)},
    }
    base_ent, _ = run_rule_baseline(val, p_val)
    out["rule_baseline_connected_components"] = prf(base_ent, truth)

    train_recs = load_normalized({"dev_train"})
    p_train, _ = featurize(train_recs)
    lr = lr_scores(p_train, label_pairs(p_train), p_val)
    lr_scored = p_val[["a", "b"]].assign(score=lr)
    from src.resolution.resolve import resolve
    lr_ent, _ = resolve(val, lr_scored, 0.5, 0.5)
    out["logistic_regression_conflict_aware_t0.5"] = prf(lr_ent, truth)

    naive = run_batch(val, scorer, conflict_aware=False, pairs=p_val)
    out["lightgbm_naive_components"] = prf(naive.entity_of, truth)
    final = run_batch(val, scorer, conflict_aware=True, pairs=p_val)
    out["lightgbm_conflict_aware"] = {**prf(final.entity_of, truth),
                                      "review_queue": len(final.reviews)}
    out["lightgbm_conflict_aware_oracle_review"] = prf(
        apply_oracle_review(final.entity_of, final.reviews, truth), truth)
    out["twin_separation"] = {"naive": twin_separation(naive.entity_of),
                              "conflict_aware": twin_separation(final.entity_of)}

    inc = batch_then_incremental(val, scorer)
    full, full_s = full_batch(val, scorer)
    out["incremental_vs_full_batch"] = {
        "late_records": inc["late_records"],
        "incremental": {**prf(inc["entity_of"], truth),
                        "seconds_for_late_batch": round(inc["incremental_seconds"], 2)},
        "full_rerun": {**prf(full.entity_of, truth), "seconds_for_full_rerun": round(full_s, 2)},
        "late_actions": pd.Series([d.action for d in inc["decisions"]]).value_counts().to_dict(),
    }

    base_only = {r: x for r, x in val.items() if x.source_system != config.FIFTH_SOURCE}
    without = run_batch(base_only, scorer)
    with_ent = {r: e for r, e in final.entity_of.items() if r in base_only}
    out["fifth_source_effect_on_base_records"] = {
        "without_fifth_source": prf(without.entity_of, truth.loc[list(base_only)]),
        "with_fifth_source": prf(with_ent, truth.loc[list(base_only)]),
        "fifth_source_records": len(val) - len(base_only),
    }
    by_src = {}
    for src in config.SOURCES:
        ids = [r for r, x in val.items() if x.source_system == src]
        if ids:
            by_src[src] = prf({r: final.entity_of[r] for r in ids}, truth.loc[ids])
    out["within_source_pairs_f1"] = by_src

    path = config.REPORTS_DIR / "ablations_dev_val.json"
    as_int = lambda o: int(o) if isinstance(o, np.integer) else o  # noqa: E731
    path.write_text(json.dumps(out, indent=2, default=as_int) + "\n")
    print(json.dumps(out, indent=2, default=str))


if __name__ == "__main__":
    main()
