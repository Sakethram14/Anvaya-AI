"""Batch grouping: confidence-ordered, conflict-aware union-find.

Pairs are processed from the highest score down. A pair at or above t_merge
merges its two clusters unless the clusters conflict. Two kinds of pair go to
the review queue and are NOT merged (precision first): a strong pair blocked by
a conflict, and a conflict-free pair in the review band [t_review, t_merge).
A band pair that also conflicts is simply not merged. Every record gets exactly
one entity id.

Review-queue hygiene (v2): at most one item per pair of clusters, at most one
review-band item per cluster (the highest-scored, since pairs arrive in score order),
and weak "known genders differ" conflicts below GENDER_REVIEW_MIN_SCORE are dropped
(on the v1 test set that reason was a true match only 2% of the time).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from src.normalization.normalize import NormRecord
from src.resolution.conflicts import ClusterSummary
from src.resolution.union_find import UnionFind

GENDER_REVIEW_MIN_SCORE = 0.90


@dataclass
class ReviewItem:
    record_a: str
    record_b: str
    score: float
    reason: str


def entity_id_for(members) -> str:
    return "E-" + min(members)


def resolve(records: dict[str, NormRecord], scored: pd.DataFrame, t_merge: float,
            t_review: float, conflict_aware: bool = True) -> tuple[dict[str, str], list[ReviewItem]]:
    """scored: DataFrame with columns a, b, score. Returns (record_id -> entity_id, review items)."""
    uf = UnionFind(records)
    summary = {rid: ClusterSummary.of([r]) for rid, r in records.items()}
    reviews: list[ReviewItem] = []
    queued_pairs: set[frozenset] = set()
    band_roots: set[str] = set()
    order = np.argsort(-scored["score"].to_numpy(), kind="stable")
    a_col, b_col, s_col = scored["a"].to_numpy(), scored["b"].to_numpy(), scored["score"].to_numpy()
    for i in order:
        s = float(s_col[i])
        if s < t_review:
            break
        a, b = a_col[i], b_col[i]
        ra, rb = uf.find(a), uf.find(b)
        if ra == rb:
            continue
        conflict = summary[ra].conflicts_with(summary[rb]) if conflict_aware else None
        if s >= t_merge and conflict is None:
            root = uf.union(ra, rb)
            other = rb if root == ra else ra
            summary[root] = summary[root].merge(summary.pop(other))
        elif frozenset((ra, rb)) in queued_pairs:
            continue
        elif s >= t_merge:                                  # strong score vs hard conflict
            if conflict == "known genders differ" and s < GENDER_REVIEW_MIN_SCORE:
                continue
            reviews.append(ReviewItem(a, b, s, conflict))
            queued_pairs.add(frozenset((ra, rb)))
        elif conflict is None and ra not in band_roots and rb not in band_roots:
            reviews.append(ReviewItem(a, b, s, "score in review band"))
            queued_pairs.add(frozenset((ra, rb)))
            band_roots.update((ra, rb))
        # weak score + conflict: the conflict confirms a non-match; nothing to review
    entity_of = {}
    for members in uf.groups().values():
        eid = entity_id_for(members)
        for m in members:
            entity_of[m] = eid
    return entity_of, reviews


def connected_components(records, pairs_ab: pd.DataFrame) -> dict[str, str]:
    """Naive transitive closure of accepted pairs (used for the baseline and ablation)."""
    uf = UnionFind(records)
    for a, b in zip(pairs_ab["a"], pairs_ab["b"], strict=True):
        uf.union(a, b)
    return {m: entity_id_for(ms) for ms in uf.groups().values() for m in ms}
