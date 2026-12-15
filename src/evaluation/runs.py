"""Reusable evaluation runs shared by the ablation and sealed-test scripts."""

from __future__ import annotations

import time

import pandas as pd

from src.models.lgbm import Scorer
from src.normalization.load import load_partitions
from src.normalization.normalize import NormRecord
from src.pipeline import run_batch
from src.resolution.incremental import IncrementalResolver, InMemoryStore


def split_late(records: dict[str, NormRecord]) -> tuple[dict, list[NormRecord]]:
    parts = load_partitions().set_index("record_id")
    late_ids = {r for r in records if parts.at[r, "is_late"] == 1}
    base = {r: rec for r, rec in records.items() if r not in late_ids}
    late = sorted((records[r] for r in late_ids),
                  key=lambda x: (x.record_date or pd.Timestamp.min.date(), x.record_id))
    return base, late


def batch_then_incremental(records: dict[str, NormRecord], scorer: Scorer) -> dict:
    """Batch on the base records, then link the late batch one record at a time."""
    base, late = split_late(records)
    t0 = time.time()
    batch = run_batch(base, scorer)
    t1 = time.time()
    store = InMemoryStore(base, batch.entity_of)
    resolver = IncrementalResolver(store, scorer)
    decisions = [resolver.ingest(r) for r in late]
    t2 = time.time()
    reviews = batch.reviews + [rv for d in decisions for rv in d.reviews]
    return {"entity_of": store.assignments, "reviews": reviews, "batch": batch,
            "decisions": decisions, "base_records": len(base), "late_records": len(late),
            "batch_seconds": t1 - t0, "incremental_seconds": t2 - t1}


def full_batch(records: dict[str, NormRecord], scorer: Scorer):
    t0 = time.time()
    res = run_batch(records, scorer)
    return res, time.time() - t0
