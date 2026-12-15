"""Batch candidate generation from blocking keys (in memory, for the batch pipeline).
The API and incremental paths retrieve the same keys, with the same per-pass caps and
refinement, from PostgreSQL (src/db/store.py).

Memory-conscious: records and key values are integer-coded and pairs are built with
numpy per block, so the 145k-record history partition fits in a few hundred MB.
"""

from __future__ import annotations

from collections import defaultdict

import numpy as np
import pandas as pd

from src.blocking.keys import ASYMMETRIC, KEY_TYPES, PASS_CAPS, REFINE_BY, blocking_keys, refine_value
from src.normalization.normalize import NormRecord

PASS_BIT = {k: 1 << i for i, k in enumerate(KEY_TYPES)}


def key_frame(records: dict[str, NormRecord]) -> pd.DataFrame:
    rows = [(k, v, rid) for rid, r in records.items() for k, v in blocking_keys(r)]
    return pd.DataFrame(rows, columns=["key_type", "key_value", "record_id"])


def passes_label(mask: int) -> str:
    return "+".join(k for k, bit in PASS_BIT.items() if mask & bit)


def _pairs_of(members: np.ndarray, n: int) -> np.ndarray:
    members = np.sort(members)
    i, j = np.triu_indices(len(members), k=1)
    return members[i] * n + members[j]


def candidate_pairs(records: dict[str, NormRecord], caps: dict[str, int] | None = None,
                    passes=KEY_TYPES, refine: bool = True) -> tuple[pd.DataFrame, dict]:
    """Returns (pairs[a, b, passes], stats) with a < b; passes is a bitmask of key types."""
    caps = {**PASS_CAPS, **(caps or {})}
    ids = np.array(sorted(records))
    n = len(ids)
    code = {rid: i for i, rid in enumerate(ids)}
    rec_codes, block_codes = [], []
    block_index: dict[tuple[str, str], int] = {}
    block_type: list[str] = []
    cross: dict[str, dict[str, list[int]]] = defaultdict(lambda: {"i": [], "f": []})
    for rid in ids:
        rc = code[rid]
        for k, v in blocking_keys(records[rid]):
            if k not in passes:
                continue
            if k in ASYMMETRIC:
                cross[f"{k}\t{v[2:]}"][v[0]].append(rc)
                continue
            b = block_index.get((k, v))
            if b is None:
                b = block_index[(k, v)] = len(block_type)
                block_type.append(k)
            rec_codes.append(rc)
            block_codes.append(b)
    rec_codes = np.asarray(rec_codes, dtype=np.int64)
    block_codes = np.asarray(block_codes, dtype=np.int64)
    sizes = np.bincount(block_codes, minlength=len(block_type)) if len(block_codes) else np.zeros(0, int)
    order = np.argsort(block_codes, kind="stable")
    rec_sorted = rec_codes[order]
    starts = np.concatenate([[0], np.cumsum(sizes)]).astype(np.int64)
    cap_of = np.array([caps[t] for t in block_type], dtype=np.int64)
    bit_of = np.array([PASS_BIT[t] for t in block_type], dtype=np.int64)

    pair_keys, pair_bits = [], []
    for b in np.nonzero((sizes >= 2) & (sizes <= cap_of))[0]:
        pk = _pairs_of(rec_sorted[starts[b]:starts[b + 1]], n)
        pair_keys.append(pk)
        pair_bits.append(np.full(len(pk), bit_of[b], dtype=np.int64))
    oversized = np.nonzero(sizes > cap_of)[0]
    refined_blocks = 0
    for b in oversized:
        how = REFINE_BY.get(block_type[b]) if refine else None
        if how is None:
            continue
        groups: dict[str, list[int]] = defaultdict(list)
        for rc in rec_sorted[starts[b]:starts[b + 1]]:
            val = refine_value(records[ids[rc]], how)
            if val is not None:
                groups[val].append(rc)
        for members in groups.values():
            if 2 <= len(members) <= cap_of[b]:
                pk = _pairs_of(np.asarray(members, dtype=np.int64), n)
                pair_keys.append(pk)
                pair_bits.append(np.full(len(pk), bit_of[b], dtype=np.int64))
                refined_blocks += 1
    skipped_cross = 0
    for key, roles in cross.items():
        ini, full = roles["i"], roles["f"]
        if not ini or not full:
            continue
        kt = key.split("\t", 1)[0]
        if len(full) > caps[kt]:
            skipped_cross += 1
            continue
        a = np.repeat(np.asarray(ini, dtype=np.int64), len(full))
        f = np.tile(np.asarray(full, dtype=np.int64), len(ini))
        keep = a != f
        lo, hi = np.minimum(a[keep], f[keep]), np.maximum(a[keep], f[keep])
        pair_keys.append(lo * n + hi)
        pair_bits.append(np.full(len(lo), PASS_BIT[kt], dtype=np.int64))
    if pair_keys:
        pk, pb = np.concatenate(pair_keys), np.concatenate(pair_bits)
        uniq, inv = np.unique(pk, return_inverse=True)
        mask = np.zeros(len(uniq), dtype=np.int64)
        np.bitwise_or.at(mask, inv, pb)
    else:
        uniq, mask = np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
    pairs = pd.DataFrame({"a": ids[uniq // n] if n else [], "b": ids[uniq % n] if n else [],
                          "passes": mask})
    stats = {"records": n, "key_rows": int(len(rec_codes)),
             "oversized_blocks": int(len(oversized) + skipped_cross),
             "refined_sub_blocks": refined_blocks,
             "pairs": int(len(pairs)), "all_pairs": n * (n - 1) // 2,
             "reduction_ratio": 1 - len(pairs) / max(1, n * (n - 1) // 2)}
    return pairs, stats
