"""Read raw source files and the partition list, and normalise them.

Pipeline code reads data/raw and data/splits only. data/truth is read solely by
src/evaluation (enforced by tests/test_leakage.py).
"""

from __future__ import annotations

import pandas as pd

from src import config
from src.adapters.base import get_adapter
from src.normalization.normalize import NormRecord, normalize


def read_csv(path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False)


SEALED_PARTITIONS = {"test", "holdout"}


def load_partitions() -> pd.DataFrame:
    """record_id, partition, is_late. Records listed in splits/holdout_v2.csv (carved out of
    history, sealed before any v2 modelling) get partition 'holdout' and their own late flags."""
    df = read_csv(config.SPLITS_DIR / "record_partition.csv")
    df["is_late"] = df["is_late"].astype(int)
    hold_path = config.SPLITS_DIR / "holdout_v2.csv"
    if hold_path.exists():
        hold = read_csv(hold_path).set_index("record_id")["is_late"].astype(int)
        mask = df["record_id"].isin(hold.index)
        df.loc[mask, "partition"] = "holdout"
        df.loc[mask, "is_late"] = df.loc[mask, "record_id"].map(hold).values
    return df


def load_raw_rows(sources=None) -> list[tuple[str, dict]]:
    rows = []
    for src in sources or config.SOURCES:
        path = config.RAW_DIR / f"{src}.csv"
        if not path.exists():
            continue
        for row in read_csv(path).to_dict("records"):
            rows.append((src, row))
    return rows


def load_normalized(partitions: set[str] | None = None, sources=None) -> dict[str, NormRecord]:
    """record_id -> NormRecord, restricted to the given partitions (None = all)."""
    keep = None
    if partitions is not None:
        parts = load_partitions()
        keep = set(parts.loc[parts["partition"].isin(partitions), "record_id"])
    out: dict[str, NormRecord] = {}
    for src, row in load_raw_rows(sources):
        if keep is not None and row["record_id"] not in keep:
            continue
        rec = normalize(get_adapter(src).parse(row))
        rec.raw = row
        out[row["record_id"]] = rec
    return dict(sorted(out.items()))
