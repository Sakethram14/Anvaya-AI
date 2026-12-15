"""API regressions: no 500s on bad data, consistent /match, record inspection, review
summaries and filters, detach, optional API key and rate limit."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import LIMITER, app
from tests.conftest import requires_db


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def unique_name() -> str:
    letters = "".join(chr(ord("a") + int(c, 16) % 26) for c in uuid.uuid4().hex[:8])
    return f"Zq{letters} Apiperson"


def payload(**over):
    body = {"source_system": "clinic", "source_record_id": f"TEST-{uuid.uuid4().hex[:10]}",
            "full_name": "Sreenivas K Reddy", "date_of_birth": "15/06/1987", "gender": "M",
            "phone": "98450 12345", "pincode": "600040", "record_date": "2026-12-15"}
    body.update(over)
    return body


def test_api_key_and_rate_limit(client, monkeypatch):
    monkeypatch.setenv("API_KEY", "s3cret")
    assert client.post("/api/v1/match", json={}).status_code == 401
    assert client.get("/version").status_code == 200          # system endpoints stay open
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "2")
    LIMITER.hits.clear()
    headers = {"X-API-Key": "s3cret"}
    codes = [client.post("/api/v1/match", json={"source_system": "clinic"}, headers=headers).status_code
             for _ in range(3)]
    assert codes[:2] == [422, 422] and codes[2] == 429
    LIMITER.hits.clear()


@requires_db
def test_bad_email_and_dirty_pincode_do_not_crash(client):
    r = client.post("/api/v1/records", json=payload(full_name="Email Test Person", phone="9000022222",
                                                    email="not-an-email", pincode=" 600 040 "))
    assert r.status_code == 201, r.text
    detail = client.get(f"/api/v1/records/{r.json()['record_id']}").json()
    assert detail["email"] is None and detail["pincode"] == "600040"
    assert detail["raw_payload"]["email"] == "not-an-email"   # raw value kept


@requires_db
def test_record_detail_and_404(client):
    r = client.post("/api/v1/records", json=payload(full_name="Detail Test Person", phone="9000033333"))
    rid = r.json()["record_id"]
    d = client.get(f"/api/v1/records/{rid}")
    assert d.status_code == 200 and d.json()["entity_id"] == r.json()["entity_id"]
    assert client.get("/api/v1/records/R9999999").status_code == 404


@requires_db
def test_match_is_consistent_and_excludes_the_record_itself(client):
    body = payload(full_name=unique_name(), phone="7" + str(uuid.uuid4().int)[:9],
                   date_of_birth="1970-01-02")
    first = client.post("/api/v1/records", json=body).json()
    m = client.post("/api/v1/match", json=body).json()
    assert m["would_decide"]["action"] == "existing"
    assert first["record_id"] not in [c["record_id"] for c in m["candidates"]]
    # a fresh copy of the same person: if a candidate clears t_merge, the decision attaches
    other = {**body, "source_record_id": "OTHER-" + uuid.uuid4().hex[:8]}
    m2 = client.post("/api/v1/match", json=other).json()
    t_merge = client.get("/version").json()["thresholds"]["t_merge"]
    best = max((c["score"] for c in m2["candidates"]), default=0)
    assert (m2["would_decide"]["action"] == "attach") == (best >= t_merge) or \
        m2["would_decide"]["reviews"]  # a strong but conflicting candidate goes to review


@requires_db
def test_reviews_have_summaries_and_filters(client):
    reasons = client.get("/api/v1/reviews/reasons").json()
    if not reasons:
        pytest.skip("empty review queue")
    reason = reasons[0]["reason"]
    rows = client.get("/api/v1/reviews", params={"reason": reason, "sort": "score_desc", "limit": 5}).json()
    assert rows and all(r["reason"] == reason for r in rows)
    assert [r["score"] for r in rows] == sorted((r["score"] for r in rows), reverse=True)
    assert rows[0]["record_a_summary"]["record_id"] == rows[0]["record_a"]
    assert client.get("/api/v1/reviews", params={"min_score": 0.99, "max_score": 0.2}).json() == []


@requires_db
def test_detach_endpoint(client):
    # unique name, phone AND date of birth: the test database persists between runs, and with a
    # fixed DOB the first record could attach to an earlier run's "Zq... Apiperson" entity
    name, phone = unique_name(), "7" + str(uuid.uuid4().int)[:9]
    n = uuid.uuid4().int
    dob = f"{1940 + n % 50}-{1 + n // 50 % 12:02d}-{1 + n // 600 % 28:02d}"
    a = client.post("/api/v1/records", json=payload(full_name=name, phone=phone, date_of_birth=dob)).json()
    b = client.post("/api/v1/records", json=payload(full_name=name, phone=phone, date_of_birth=dob)).json()
    if a["action"] != "new_entity" or b["action"] != "attach":
        pytest.skip("records did not form a fresh two-record entity")
    r = client.post(f"/api/v1/records/{b['record_id']}/detach", json={"reason": "test split"})
    assert r.status_code == 200 and r.json()["from_entity"] == a["entity_id"]
    assert client.post(f"/api/v1/records/{a['record_id']}/detach",
                       json={"reason": "alone now"}).status_code == 409


@requires_db
def test_merged_entity_id_resolves_to_survivor(client):
    rows = client.get("/api/v1/reviews", params={"limit": 200, "sort": "score_desc"}).json()
    rows = [r for r in rows if r["record_a_summary"]["entity_id"] != r["record_b_summary"]["entity_id"]]
    if not rows:
        pytest.skip("no reviewable pair")
    out = client.patch(f"/api/v1/reviews/{rows[0]['review_id']}", json={"decision": "accept"}).json()
    ent = client.get(f"/api/v1/entities/{out['merged']}/records").json()
    assert ent["status"] == "merged" and ent["merged_into"] == out["entity_id"] and ent["records"]
