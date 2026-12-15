"""Incremental linking with the in-memory store (same resolver logic as the database path)."""

import lightgbm as lgb
import numpy as np
import pandas as pd
import pytest

from src.features.similarity import FEATURES
from src.models.lgbm import Scorer
from src.resolution.incremental import IncrementalResolver, InMemoryStore


@pytest.fixture(scope="module")
def toy_scorer():
    """A tiny model trained on synthetic feature rows: high name+dob+phone agreement = match."""
    rng = np.random.default_rng(0)
    n = 400
    x = pd.DataFrame(rng.random((n, len(FEATURES))), columns=FEATURES)
    y = ((x["name_jw"] > 0.5) & (x["dob_exact"] > 0.5)).astype(int)
    for col in ("dob_exact", "phone_exact"):
        x[col] = (x[col] > 0.5).astype(float)
    booster = lgb.train({"objective": "binary", "verbose": -1, "min_data_in_leaf": 5, "seed": 1},
                        lgb.Dataset(x, label=y), num_boost_round=30)
    return Scorer(booster, t_merge=0.5, t_review=0.2)


def test_attach_new_and_idempotent(rec, toy_scorer):
    base = rec("R0000001")
    store = InMemoryStore({base.record_id: base}, {base.record_id: "E-R0000001"})
    resolver = IncrementalResolver(store, toy_scorer)

    dup = rec("R0000002", name="Sreenivas K Reddy")
    d = resolver.ingest(dup)
    assert d.action == "attach" and d.entity_id == "E-R0000001"

    stranger = rec("R0000003", name="Ayesha Khan", dob="1999-09-09", phone="7000000000",
                   insurance="555501", pincode="400001", address="Mumbai")
    d2 = resolver.ingest(stranger)
    assert d2.action == "new_entity" and d2.entity_id == "E-R0000003"

    again = resolver.ingest(rec("R0000002", name="Sreenivas K Reddy"))
    assert again.action == "existing"
    assert store.assignments == {"R0000001": "E-R0000001", "R0000002": "E-R0000001",
                                 "R0000003": "E-R0000003"}


def test_existing_entity_ids_stay_stable(rec, toy_scorer):
    a, b = rec("R0000001"), rec("R0000005")
    store = InMemoryStore({a.record_id: a, b.record_id: b},
                          {a.record_id: "E-R0000001", b.record_id: "E-R0000001"})
    IncrementalResolver(store, toy_scorer).ingest(rec("R0000009", name="S K Reddy"))
    assert store.assignments["R0000001"] == store.assignments["R0000005"] == "E-R0000001"


def test_conflicting_candidate_creates_singleton_and_review(rec, toy_scorer):
    base = rec("R0000001", name="Karthik Ramesh", dob="2010-04-05")
    store = InMemoryStore({base.record_id: base}, {base.record_id: "E-R0000001"})
    d = IncrementalResolver(store, toy_scorer).ingest(
        rec("R0000002", name="Kavya Ramesh", dob="2010-04-05", gender=None))
    assert d.action == "new_entity"
    assert any("twins" in r.reason for r in d.reviews) or d.score is None or d.score < 0.5
