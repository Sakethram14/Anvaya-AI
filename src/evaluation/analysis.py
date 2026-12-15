"""Evaluation helpers that need ground truth: oracle review, twin separation and
error analysis (false merges and missed links by cause, source pair, field and noise type)."""

from __future__ import annotations

import itertools
from collections import Counter

import pandas as pd

from src import config
from src.normalization.normalize import NormRecord
from src.resolution.resolve import ReviewItem
from src.resolution.union_find import UnionFind


def apply_oracle_review(entity_of: dict[str, str], reviews: list[ReviewItem],
                        truth: pd.Series) -> dict[str, str]:
    """What a perfect human reviewer would produce: accept exactly the true review pairs."""
    uf = UnionFind(sorted(set(entity_of.values())))
    for r in reviews:
        if truth[r.record_a] == truth[r.record_b]:
            uf.union(entity_of[r.record_a], entity_of[r.record_b])
    return {rid: uf.find(eid) for rid, eid in entity_of.items()}


def twin_separation(entity_of: dict[str, str]) -> dict:
    """Share of labelled twin pairs (dev_pairs.csv) that were kept in different entities."""
    pairs = pd.read_csv(config.TRUTH_DIR / "dev_pairs.csv", dtype=str)
    tw = pairs[(pairs["pair_type"] == "twin") & pairs["record_a"].isin(entity_of)
               & pairs["record_b"].isin(entity_of)]
    if tw.empty:
        return {"twin_pairs": 0, "kept_apart": None}
    apart = (tw["record_a"].map(entity_of) != tw["record_b"].map(entity_of)).mean()
    return {"twin_pairs": int(len(tw)), "kept_apart": float(apart)}


def _field_diffs(a: NormRecord, b: NormRecord) -> list[str]:
    out = []
    if not (a.dob and b.dob):
        out.append("dob_missing")
    elif a.dob != b.dob:
        out.append("dob_differs")
    if not (a.phone and b.phone):
        out.append("phone_missing")
    elif a.phone != b.phone:
        out.append("phone_differs")
    if set(a.full_tokens) != set(b.full_tokens):
        out.append("name_differs")
    if a.insurance and b.insurance and a.insurance != b.insurance:
        out.append("insurance_differs")
    if a.pincode and b.pincode and a.pincode != b.pincode:
        out.append("pincode_differs")
    return out


def error_analysis(records: dict[str, NormRecord], entity_of: dict[str, str], truth: pd.Series,
                   scored_pairs: pd.DataFrame, reviews: list[ReviewItem], t_merge: float,
                   tags: pd.Series, examples: int = 10) -> dict:
    """Enumerates false-merge and missed-link pairs (clusters are small, so this is cheap)."""
    pred = pd.Series(entity_of)
    true = truth.reindex(pred.index)
    score = {(a, b): s for a, b, s in
             zip(scored_pairs["a"], scored_pairs["b"], scored_pairs["score"], strict=True)}
    review_reason = {tuple(sorted((r.record_a, r.record_b))): r.reason for r in reviews}

    false_merges, missed = [], []
    for _, ids in pred.groupby(pred).groups.items():
        for a, b in itertools.combinations(sorted(ids), 2):
            if true[a] != true[b]:
                false_merges.append((a, b))
    for _, ids in true.groupby(true).groups.items():
        for a, b in itertools.combinations(sorted(ids), 2):
            if pred[a] != pred[b]:
                missed.append((a, b))

    def cause(a, b):
        if (a, b) not in score:
            return "not a blocking candidate"
        if (a, b) in review_reason:
            return "review: " + review_reason[(a, b)]
        if score[(a, b)] < t_merge:
            return "scored below merge threshold"
        return "blocked by a conflicting cluster member"

    def summarise(pairs, with_cause):
        src = Counter(" / ".join(sorted((records[a].source_system, records[b].source_system)))
                      for a, b in pairs)
        fields = Counter(f for a, b in pairs for f in _field_diffs(records[a], records[b]))
        noise = Counter(t for a, b in pairs for rid in (a, b)
                        for t in str(tags.get(rid, "")).split("|") if t)
        out = {"pairs": len(pairs),
               "by_source_pair": dict(src.most_common()),
               "by_field_difference": dict(fields.most_common()),
               "by_noise_tag": dict(noise.most_common(12))}
        if with_cause:
            out["by_cause"] = dict(Counter(cause(a, b) for a, b in pairs).most_common())
        out["examples"] = [
            {"a": records[a].full_name_norm, "b": records[b].full_name_norm,
             "a_dob": str(records[a].dob), "b_dob": str(records[b].dob),
             "a_source": records[a].source_system, "b_source": records[b].source_system,
             "score": None if (a, b) not in score else round(float(score[(a, b)]), 3),
             "noise": [tags.get(a, ""), tags.get(b, "")]}
            for a, b in pairs[:examples]]
        return out

    sizes_pred = pred.value_counts().value_counts().sort_index()
    sizes_true = true.value_counts().value_counts().sort_index()
    return {
        "false_merges": summarise(false_merges, with_cause=False),
        "missed_links": summarise(missed, with_cause=True),
        "cluster_sizes": {"predicted": {int(k): int(v) for k, v in sizes_pred.items()},
                          "true": {int(k): int(v) for k, v in sizes_true.items()}},
        "review_queue": len(reviews),
    }
