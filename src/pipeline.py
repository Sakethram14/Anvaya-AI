"""Batch pipeline: normalised records -> candidates -> features -> scores -> entities."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from src.blocking.candidates import candidate_pairs
from src.features.similarity import pair_features
from src.models.lgbm import Scorer
from src.models.rules import rule_decisions
from src.normalization.normalize import NormRecord
from src.resolution.resolve import ReviewItem, connected_components, resolve


@dataclass
class BatchResult:
    entity_of: dict[str, str]
    reviews: list[ReviewItem]
    pairs: pd.DataFrame
    timings: dict = field(default_factory=dict)
    blocking_stats: dict = field(default_factory=dict)


def featurize(records: dict[str, NormRecord]) -> tuple[pd.DataFrame, dict]:
    pairs, stats = candidate_pairs(records)
    feats = pair_features(records, pairs)
    return pd.concat([pairs, feats], axis=1), stats


CHUNK = 200_000


def score_in_chunks(records: dict[str, NormRecord], pairs: pd.DataFrame, scorer: Scorer) -> np.ndarray:
    """Features are computed and scored chunk by chunk and then discarded, so memory
    stays flat even for millions of candidate pairs."""
    scores = np.empty(len(pairs), dtype=np.float32)
    for i in range(0, len(pairs), CHUNK):
        chunk = pairs.iloc[i:i + CHUNK]
        scores[i:i + len(chunk)] = scorer.score(pair_features(records, chunk))
    return scores


def run_batch(records: dict[str, NormRecord], scorer: Scorer, conflict_aware: bool = True,
              t_merge: float | None = None, t_review: float | None = None,
              pairs: pd.DataFrame | None = None) -> BatchResult:
    """pairs: optional precomputed candidate pairs WITH feature columns (dev experiments).
    Without it, candidates are generated and scored in chunks (features not kept)."""
    t0 = time.time()
    stats = {}
    if pairs is None:
        pairs, stats = candidate_pairs(records)
        pairs = pairs[["a", "b"]].copy()
        pairs["score"] = score_in_chunks(records, pairs, scorer)
        t2 = time.time()
    else:
        pairs = pairs.copy()
        pairs["score"] = scorer.score(pairs)
        t2 = time.time()
    entity_of, reviews = resolve(records, pairs[["a", "b", "score"]],
                                 scorer.t_merge if t_merge is None else t_merge,
                                 scorer.t_review if t_review is None else t_review,
                                 conflict_aware=conflict_aware)
    t3 = time.time()
    return BatchResult(entity_of, reviews, pairs,
                       {"block_feature_score_s": round(t2 - t0, 2), "group_s": round(t3 - t2, 2)},
                       stats)


def run_rule_baseline(records: dict[str, NormRecord], pairs: pd.DataFrame | None = None):
    """Level 1 baseline: rule decisions on candidate pairs + naive connected components."""
    if pairs is None:
        pairs, _ = featurize(records)
    decisions = rule_decisions(pairs)
    accepted = pairs.loc[decisions == 1, ["a", "b"]]
    return connected_components(records, accepted), decisions
