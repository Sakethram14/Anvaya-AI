"""v2.1 regressions from the external code review (docs/changelog_v2_1.md, second table)."""

from __future__ import annotations

import threading
import uuid

import numpy as np
import pandas as pd
import psycopg
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

import app.main as api
from src import config
from src.blocking.keys import blocking_keys, lock_keys, lookup_keys
from src.models.rules import rule_decisions, rule_reason
from src.normalization.normalize import ascii_digits, normalize_address, normalize_phone, normalize_pincode
from tests.conftest import requires_db

POSITIVE = {"phone and name agree", "date of birth and name agree",
            "date of birth matches with day/month swapped, name agrees", "insurance number and name agree"}


# ----------------------------------------------------------------- rate limit
def test_rate_limit_cannot_be_bypassed_with_made_up_api_keys(monkeypatch):
    monkeypatch.setenv("API_KEY", "")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "2")
    monkeypatch.setattr(api, "LIMITER", api.RateLimiter())
    client = TestClient(api.app)  # no lifespan: the guard answers before any route or DB
    codes = [client.get("/api/v1/no-such-route", headers={"X-API-Key": uuid.uuid4().hex}).status_code
             for _ in range(3)]
    assert codes[:2] == [404, 404] and codes[2] == 429


def test_rate_limit_is_per_key_when_keys_are_enforced(monkeypatch):
    monkeypatch.setenv("API_KEY", "k1")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1")
    monkeypatch.setattr(api, "LIMITER", api.RateLimiter())
    client = TestClient(api.app)
    assert client.get("/api/v1/x", headers={"X-API-Key": "wrong"}).status_code == 401  # never counted
    assert client.get("/api/v1/x", headers={"X-API-Key": "k1"}).status_code == 404
    assert client.get("/api/v1/x", headers={"X-API-Key": "k1"}).status_code == 429


# --------------------------------------------------------------- lock keys
def test_records_linked_only_by_the_asymmetric_pass_share_a_lock(rec):
    short = rec("R0000001", name="Rahul B", dob=None, phone=None, pincode=None, insurance=None, address=None)
    full = rec("R0000002", name="Rahul Banerjee", dob=None, phone=None, pincode=None, insurance=None,
               address=None)
    # they find each other through init_surname ...
    assert set(lookup_keys(short)) & set(blocking_keys(full))
    # ... but their raw keys differ by role, which used to give disjoint advisory locks
    assert not {k for k in blocking_keys(short) if k[0] == "init_surname"} & set(blocking_keys(full))
    assert set(lock_keys(short)) & set(lock_keys(full))


# ---------------------------------------------------------- unicode digits
def test_non_ascii_digits_are_converted_not_passed_to_the_database():
    assert normalize_phone("९८४५०१२३४५") == "9845012345"        # Devanagari
    assert normalize_phone("৯৮৪৫০১২৩৪৫") == "9845012345"         # Bengali
    assert normalize_pincode("६०००४०") == "600040"
    assert normalize_address("Anna Nagar, Chennai ६०० ०४०")[1] == "600040"
    assert ascii_digits("abc") == "abc" and ascii_digits(None) is None


@requires_db
def test_devanagari_phone_is_ingested_not_rejected():
    body = {"source_system": "clinic", "source_record_id": f"TEST-{uuid.uuid4().hex[:10]}",
            "full_name": "Unicode Digitcheck", "phone": "९८४५०१२३४५", "pincode": "६०००४०",
            "record_date": "2026-12-15"}
    with TestClient(api.app) as client:
        r = client.post("/api/v1/records", json=body)
        assert r.status_code == 201, r.text
        detail = client.get(f"/api/v1/records/{r.json()['record_id']}").json()
    assert detail["phone"] == "9845012345" and detail["pincode"] == "600040"


# ------------------------------------------------------------- rule reasons
def test_rule_reason_is_positive_exactly_when_the_rules_match():
    rng = np.random.default_rng(7)
    n = 4000

    def col(values):
        return rng.choice(np.asarray(values, dtype=float), n)

    f = pd.DataFrame({
        "gender_agree": col([0, 1, np.nan]), "dob_diff_days": col([0, 30, 500, np.nan]),
        "dob_swap": col([0, 1, np.nan]), "ins_dist": col([0, 1, 2, 3, np.nan]),
        "year_diff": col([0, 1, 2, 3, np.nan]), "phone_exact": col([0, 1, np.nan]),
        "token_set": col([0.5, 0.85, 1.0, np.nan]), "dob_exact": col([0, 1, np.nan]),
        "best_token_avg": col([0.5, 0.9, 0.92, 1.0, np.nan]),
    })
    decided = rule_decisions(f)
    for i in range(n):
        assert (rule_reason(f.iloc[i]) in POSITIVE) == bool(decided.iloc[i]), f.iloc[i].to_dict()


# ------------------------------------------------------- detach vs. merge
def _conn():
    return psycopg.connect(config.DATABASE_URL, autocommit=True, row_factory=dict_row)


@requires_db
def test_detach_waiting_on_a_merge_follows_the_record_to_the_survivor(rec):
    """A merge moves the record while detach waits for the entity lock. Detach used to count
    the now-empty old entity and answer 409 'already alone'; it must detach from the survivor."""
    from src.db.store import PgStore
    from src.resolution.incremental import Decision

    with _conn() as c:
        store = PgStore(c)
        keep, gone = f"E-T{uuid.uuid4().hex[:10]}", f"E-T{uuid.uuid4().hex[:10]}"
        c.execute("INSERT INTO patient_entities (entity_id) VALUES (%s), (%s)", (keep, gone))
        recs = []
        for ent in (keep, gone, gone):
            r = rec("A" + uuid.uuid4().hex[:12], name="Merge Race", phone=None, source="clinic")
            r.source_record_id, r.raw = f"T-{uuid.uuid4().hex[:10]}", {"test": True}
            with store.atomic(r):
                store.save(r, Decision(r.record_id, ent, "attach", 0.9, "test"), "test")
            recs.append(r)
        target = recs[1].record_id  # in `gone`, which is about to be merged into `keep`

    merger = _conn()
    merger.execute("BEGIN")
    merger.execute("SELECT 1 FROM patient_entities WHERE entity_id = %s FOR UPDATE", (gone,))
    result = {}

    def detach():
        with _conn() as c2:
            try:
                result["out"] = PgStore(c2).detach_record(target, "race test")
            except Exception as exc:  # noqa: BLE001
                result["err"] = exc

    t = threading.Thread(target=detach)
    t.start()
    t.join(timeout=1.0)
    assert t.is_alive(), "detach should be waiting for the entity lock"
    merger.execute("UPDATE entity_links SET entity_id = %s WHERE entity_id = %s", (keep, gone))
    merger.execute("UPDATE patient_entities SET status = 'merged', merged_into = %s WHERE entity_id = %s",
                   (keep, gone))
    merger.execute("COMMIT")
    merger.close()
    t.join(timeout=10)
    assert "err" not in result, result.get("err")
    assert result["out"]["from_entity"] == keep
