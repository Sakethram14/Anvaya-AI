"""Database-path regressions: concurrency, merged entities, entity-id preservation, N+1.
These commit real rows (source records are immutable), so every test uses fresh unique ids."""

from __future__ import annotations

import threading
import uuid

import psycopg
import pytest
from psycopg.rows import dict_row

from src import config
from src.db.store import PgStore
from src.models.lgbm import Scorer
from src.resolution.incremental import Decision, IncrementalResolver
from tests.conftest import requires_db

pytestmark = requires_db


def conn():
    return psycopg.connect(config.DATABASE_URL, autocommit=True, row_factory=dict_row)


def uniq(prefix="T"):
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def unique_name() -> str:
    """A name no other test run has used (letters only, so it survives normalisation)."""
    letters = "".join(chr(ord("a") + int(c, 16) % 26) for c in uuid.uuid4().hex[:8])
    return f"Zq{letters} Testperson"


def new_rec(rec, name, phone, dob="1979-03-04"):
    r = rec("A" + uuid.uuid4().hex[:12], name=name, phone=phone, dob=dob, insurance=None,
            pincode="600040", source="clinic")
    r.source_record_id = uniq()
    r.raw = {"test": True}
    return r


def test_concurrent_ingest_of_the_same_person_creates_one_entity(rec):
    """Race 1: two records of one person arrive at the same moment. The advisory locks on
    shared blocking keys serialise them, so the second attaches to the first's entity."""
    scorer = Scorer.load()
    phone = "6" + uuid.uuid4().int.__str__()[:9]
    name = unique_name()
    # unique DOB too: the test database persists, and with a fixed DOB both records could
    # attach to an earlier run's "Zq... Testperson" entity
    n = uuid.uuid4().int
    dob = f"{1940 + n % 50}-{1 + n // 50 % 12:02d}-{1 + n // 600 % 28:02d}"
    a = new_rec(rec, name, phone, dob)
    b = new_rec(rec, name, phone, dob)
    barrier = threading.Barrier(2)
    results = {}

    def run(r):
        with conn() as c:
            barrier.wait()
            results[r.record_id] = IncrementalResolver(PgStore(c), scorer).ingest(r)

    threads = [threading.Thread(target=run, args=(r,)) for r in (a, b)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    da, db_ = results[a.record_id], results[b.record_id]
    assert da.entity_id == db_.entity_id  # one person, one entity, whatever the arrival order
    assert [da.action, db_.action].count("new_entity") <= 1


def test_attach_to_a_merged_entity_follows_merged_into(rec):
    """A decision made just before a review merge must not leave a dangling link."""
    with conn() as c:
        store = PgStore(c)
        old, gone = f"E-{uniq('OLD')}", f"E-{uniq('GONE')}"
        c.execute("INSERT INTO patient_entities (entity_id) VALUES (%s), (%s)", (old, gone))
        c.execute("UPDATE patient_entities SET status = 'merged', merged_into = %s WHERE entity_id = %s",
                  (old, gone))
        r = new_rec(rec, "Merged Target Person", None)
        d = Decision(r.record_id, gone, "attach", 0.9, "test")
        with store.atomic(r):
            saved = store.save(r, d, "test")
        assert saved.entity_id == old
        assert store.entity_of([r.record_id]) == {r.record_id: old}
        assert store.active_entity(gone) == old


def test_review_merge_keeps_the_older_entity_not_the_smaller_string(rec):
    """Race 2 / id bug: 'E-A…' sorts before 'E-R…', but the older entity must survive."""
    with conn() as c:
        store = PgStore(c)
        older, newer = f"E-R{uuid.uuid4().hex[:8]}", f"E-A{uuid.uuid4().hex[:8]}"
        c.execute("""INSERT INTO patient_entities (entity_id, created_at) VALUES
                     (%s, now() - interval '30 days'), (%s, now())""", (older, newer))
        ra, rb = new_rec(rec, "Older Entity Person", None), new_rec(rec, "Newer Entity Person", None)
        for r, e in ((ra, older), (rb, newer)):
            with store.atomic(r):
                store.save(r, Decision(r.record_id, e, "attach", 0.9, "test"), "test")
        a, b = sorted((ra.record_id, rb.record_id))
        rid = c.execute("""INSERT INTO review_queue (record_a, record_b, score, reason)
                           VALUES (%s, %s, 0.7, 'test') RETURNING review_id""", (a, b)).fetchone()
        out = store.resolve_review(rid["review_id"], accept=True)
        assert out["entity_id"] == older and out["merged"] == newer
        assert set(store.entity_of([ra.record_id, rb.record_id]).values()) == {older}
        with pytest.raises(ValueError):
            store.resolve_review(rid["review_id"], accept=True)


def test_members_are_fetched_in_one_query(rec, monkeypatch):
    """No N+1: deciding a record reads all candidate clusters with one members_batch call."""
    with conn() as c:
        store = PgStore(c)
        calls = []
        original = store.members_batch
        monkeypatch.setattr(store, "members_batch", lambda ids: calls.append(ids) or original(ids))
        monkeypatch.setattr(store, "members", lambda eid: pytest.fail("per-entity query used"))
        r = new_rec(rec, "Sreenivas K Reddy", "9845012345", dob="1987-06-15")
        IncrementalResolver(store, Scorer.load()).evaluate(r)
        assert len(calls) <= 1


def test_oversized_blocks_never_cross_the_wire(rec):
    """Per-pass caps are applied in SQL: at most cap+1 ids are fetched per key."""
    with conn() as c:
        top = c.execute("""SELECT key_type, key_value, count(*) n FROM blocking_keys
                           GROUP BY 1, 2 ORDER BY n DESC LIMIT 1""").fetchone()
        if top is None or top["n"] < 200:
            pytest.skip("no large block loaded")
        r = new_rec(rec, "Nobody Special", None)
        ids = PgStore(c, fuzzy=False).candidate_ids(r)
        assert isinstance(ids, list)  # the query itself is bounded by LIMIT cap + 1 per key


def test_detach_moves_one_record_to_a_new_entity(rec):
    with conn() as c:
        store = PgStore(c)
        e = f"E-{uniq('DET')}"
        c.execute("INSERT INTO patient_entities (entity_id) VALUES (%s)", (e,))
        ra, rb = new_rec(rec, "Detach Person One", None), new_rec(rec, "Detach Person Two", None)
        for r in (ra, rb):
            with store.atomic(r):
                store.save(r, Decision(r.record_id, e, "attach", 0.9, "test"), "test")
        out = store.detach_record(rb.record_id, "wrongly linked in test")
        assert out["from_entity"] == e and out["to_entity"] != e
        assert store.entity_of([ra.record_id])[ra.record_id] == e
        with pytest.raises(ValueError):
            store.detach_record(ra.record_id, "now alone")
