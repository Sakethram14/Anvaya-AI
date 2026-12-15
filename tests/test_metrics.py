import pandas as pd
import pytest

from src.evaluation.metrics import blocking_recall, pairwise_scores


def test_pairwise_f1_matches_hand_computed_example():
    # truth: {1,2,3} {4,5}; predicted: {1,2} {3,4,5}
    truth = pd.Series({"r1": "A", "r2": "A", "r3": "A", "r4": "B", "r5": "B"})
    pred = pd.Series({"r1": "x", "r2": "x", "r3": "y", "r4": "y", "r5": "y"})
    s = pairwise_scores(pred, truth)
    # predicted pairs: (1,2) (3,4) (3,5) (4,5) -> TP (1,2) (4,5) = 2, FP = 2
    # true pairs: (1,2) (1,3) (2,3) (4,5) -> FN = 2
    assert (s["tp"], s["fp"], s["fn"]) == (2, 2, 2)
    assert s["precision"] == pytest.approx(0.5) and s["recall"] == pytest.approx(0.5)
    assert s["f1"] == pytest.approx(0.5)


def test_perfect_and_all_singletons():
    truth = pd.Series({"r1": "A", "r2": "A", "r3": "B"})
    assert pairwise_scores(truth.copy(), truth)["f1"] == 1.0
    singletons = pd.Series({"r1": "1", "r2": "2", "r3": "3"})
    s = pairwise_scores(singletons, truth)
    assert s["precision"] == 1.0 and s["recall"] == 0.0


def test_blocking_recall_counts_true_pairs_found():
    truth = pd.Series({"r1": "A", "r2": "A", "r3": "A"})
    pairs = pd.DataFrame({"a": ["r1"], "b": ["r2"]})
    assert blocking_recall(pairs, truth)["blocking_recall"] == pytest.approx(1 / 3)
