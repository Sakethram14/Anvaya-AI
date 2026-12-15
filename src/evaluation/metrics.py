"""Clustering metrics, computed exactly from the true x predicted contingency table
(no enumeration of record pairs).

Pairwise (the track metric). For true entity i and predicted entity j with overlap n_ij:
  TP = sum C(n_ij, 2);  FP = sum_j C(p_j, 2) - TP;  FN = sum_i C(t_i, 2) - TP
Pairwise scores weight big clusters quadratically, so a few large entities can mask
errors on singletons and small clusters. Two record-weighted views are reported too:
  B-cubed (per record, then averaged):
    precision_r = |pred(r) & true(r)| / |pred(r)|,  recall_r = |pred(r) & true(r)| / |true(r)|
    -> summed per cell as n_ij * n_ij / p_j and n_ij * n_ij / t_i
  Entity accuracy: share of true entities reproduced exactly (same records, nothing extra).
"""

from __future__ import annotations

import pandas as pd


def _c2(n: pd.Series) -> int:
    n = n.astype("int64")
    return int((n * (n - 1) // 2).sum())


def pairwise_scores(predicted: pd.Series, truth: pd.Series) -> dict:
    """predicted, truth: Series indexed by record_id with entity / person ids."""
    df = pd.DataFrame({"pred": predicted, "true": truth.reindex(predicted.index)})
    if df["true"].isna().any():
        raise ValueError("every predicted record needs a truth label")
    tp = _c2(df.groupby(["true", "pred"]).size())
    pred_pairs = _c2(df.groupby("pred").size())
    true_pairs = _c2(df.groupby("true").size())
    fp, fn = pred_pairs - tp, true_pairs - tp
    precision = tp / pred_pairs if pred_pairs else 1.0
    recall = tp / true_pairs if true_pairs else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "tp": tp, "fp": fp, "fn": fn,
            "records": int(len(df)), "pred_entities": int(df["pred"].nunique()),
            "true_entities": int(df["true"].nunique()), **bcubed_scores(df)}


def bcubed_scores(df: pd.DataFrame) -> dict:
    """df: columns pred, true. Record-weighted B-cubed scores plus exact-entity accuracy."""
    n = len(df)
    if n == 0:
        return {"bcubed_precision": 1.0, "bcubed_recall": 1.0, "bcubed_f1": 1.0, "entity_accuracy": 1.0}
    cells = df.groupby(["true", "pred"]).size().rename("n").reset_index()
    cells["p"] = cells["pred"].map(df.groupby("pred").size())
    cells["t"] = cells["true"].map(df.groupby("true").size())
    p = float((cells["n"] ** 2 / cells["p"]).sum() / n)
    r = float((cells["n"] ** 2 / cells["t"]).sum() / n)
    exact = int(((cells["n"] == cells["p"]) & (cells["n"] == cells["t"])).sum())
    return {"bcubed_precision": p, "bcubed_recall": r,
            "bcubed_f1": 2 * p * r / (p + r) if p + r else 0.0,
            "entity_accuracy": exact / int(df["true"].nunique())}


def pair_classification_scores(labels, decisions) -> dict:
    """Precision / recall of pair decisions over candidate pairs (Level 1 metric)."""
    labels = pd.Series(labels).astype(int).values
    decisions = pd.Series(decisions).astype(int).values
    tp = int(((labels == 1) & (decisions == 1)).sum())
    fp = int(((labels == 0) & (decisions == 1)).sum())
    fn = int(((labels == 1) & (decisions == 0)).sum())
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 1.0
    return {"precision": p, "recall": r, "f1": 2 * p * r / (p + r) if p + r else 0.0,
            "tp": tp, "fp": fp, "fn": fn}


def blocking_recall(pairs: pd.DataFrame, truth: pd.Series) -> dict:
    """Share of all true same-person pairs that appear among the candidate pairs."""
    true_pairs = _c2(truth.value_counts())
    found = int((pairs["a"].map(truth).values == pairs["b"].map(truth).values).sum())
    return {"true_pairs": true_pairs, "found": found,
            "blocking_recall": found / true_pairs if true_pairs else 1.0}
