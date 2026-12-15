"""The ONLY module allowed to read ground truth (data/truth).

Pipeline code must never import this module except for:
  * training labels for dev_train / dev_val pairs (label_pairs refuses 'test'
    unless allow_test=True, which only the final sealed evaluation passes), and
  * evaluation and error analysis.
tests/test_leakage.py enforces that no other package reads data/truth.
"""

from __future__ import annotations

from functools import lru_cache

import pandas as pd

from src import config


@lru_cache(maxsize=1)
def load_truth() -> pd.DataFrame:
    """Ground truth with the effective partition (v2 holdout records relabelled 'holdout')."""
    from src.normalization.load import load_partitions
    df = pd.read_csv(config.TRUTH_DIR / "entity_truth.csv", dtype=str, keep_default_na=False)
    df = df.set_index("record_id")
    df["partition"] = load_partitions().set_index("record_id")["partition"].reindex(df.index)
    return df


def person_of(record_ids, allow_test: bool = False) -> pd.Series:
    t = load_truth().loc[list(record_ids)]
    if not allow_test and t["partition"].isin(["test", "holdout"]).any():
        raise PermissionError("test/holdout labels are sealed: pass allow_test=True only in the "
                              "final evaluation")
    return t["person_id"]


def label_pairs(pairs: pd.DataFrame, allow_test: bool = False) -> pd.Series:
    """1 if both records of a pair belong to the same person, else 0."""
    ids = pd.unique(pd.concat([pairs["a"], pairs["b"]]))
    person = person_of(ids, allow_test=allow_test)
    return (pairs["a"].map(person).values == pairs["b"].map(person).values).astype(int)


def noise_tags(record_ids) -> pd.Series:
    return load_truth().loc[list(record_ids), "noise_tags"]
