"""API smoke tests. /version and validation run without a database; the rest need one."""

import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.main import app
from src import config
from tests.conftest import requires_db


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def payload(**over):
    body = {"source_system": "clinic", "source_record_id": f"TEST-{uuid.uuid4().hex[:10]}",
            "full_name": "Sreenivas K Reddy", "date_of_birth": "15/06/1987", "gender": "M",
            "phone": "98450 12345", "pincode": "600040", "record_date": "2026-12-15"}
    body.update(over)
    return body


def test_version_reports_sha_and_model(client):
    r = client.get("/version")
    assert r.status_code == 200
    body = r.json()
    assert body["model_version"] == config.MODEL_VERSION and body["commit_sha"]
    assert 0 < body["thresholds"]["t_review"] < body["thresholds"]["t_merge"] < 1


def test_health_answers(client):
    assert client.get("/health").status_code in (200, 503)


def test_invalid_payload_is_rejected_with_422(client):
    assert client.post("/api/v1/match", json={"source_system": "clinic"}).status_code == 422
    assert client.post("/api/v1/match", json=payload(age=200)).status_code == 422
    assert client.post("/api/v1/match", json=payload(unexpected="x")).status_code == 422


def test_openapi_documents_all_endpoints(client):
    paths = client.get("/openapi.json").json()["paths"]
    for p in ("/health", "/version", "/api/v1/match", "/api/v1/records", "/api/v1/batches",
              "/api/v1/entities/{entity_id}/records", "/api/v1/reviews"):
        assert p in paths


def test_match_evidence_documents_email(client):
    """Regression: email_exact was computed in /match but dropped by the response model."""
    schemas = client.get("/openapi.json").json()["components"]["schemas"]
    assert "email_exact" in schemas["Evidence"]["properties"]


@requires_db
def test_match_returns_email_evidence(client):
    tag = uuid.uuid4().hex[:8]
    phone = "9" + str(int(tag, 16) % 10**9).zfill(9)  # unique per run: the test DB persists
    body = dict(source_system="tpa", full_name=f"Emailcheck {tag}", phone=phone, email=f"qa.{tag}@example.in")
    stored = client.post("/api/v1/records", json=payload(**body))
    assert stored.status_code == 201
    cands = client.post("/api/v1/match", json=payload(**body)).json()["candidates"]
    mine = [c for c in cands if c["record_id"] == stored.json()["record_id"]]
    assert mine and mine[0]["evidence"]["email_exact"] == 1.0


@requires_db
def test_match_returns_ranked_candidates(client):
    r = client.post("/api/v1/match", json=payload())
    assert r.status_code == 200
    scores = [c["score"] for c in r.json()["candidates"]]
    assert scores == sorted(scores, reverse=True)


@requires_db
def test_ingest_is_idempotent_and_entity_is_readable(client):
    body = payload(full_name="Test Person Qwerty", phone="9000011111", date_of_birth="1990-02-03")
    first = client.post("/api/v1/records", json=body)
    assert first.status_code == 201
    again = client.post("/api/v1/records", json=body)
    assert again.status_code == 200 and again.json()["action"] == "existing"
    assert again.json()["entity_id"] == first.json()["entity_id"]
    ent = client.get(f"/api/v1/entities/{first.json()['entity_id']}/records")
    assert ent.status_code == 200 and ent.json()["records"]


@requires_db
def test_unknown_source_is_422(client):
    assert client.post("/api/v1/records", json=payload(source_system="nosuchsource")).status_code == 422


@requires_db
def test_batch_and_reviews_endpoints(client):
    rows = [payload(), payload()]
    r = client.post("/api/v1/batches", json={"records": rows})
    echoed = {d["source_record_id"] for d in r.json()["decisions"]}
    assert echoed == {x["source_record_id"] for x in rows}  # batch rows can be matched to decisions
    assert r.status_code == 200 and sum(r.json()["counts"].values()) == 2
    assert client.get("/api/v1/reviews?limit=5").status_code == 200
    assert client.get("/api/v1/entities/E-does-not-exist/records").status_code == 404


@requires_db
def test_record_detail_returns_payload_object_for_bulk_loaded_records(client):
    """Regression (v2.1): GET /records/{id} returned 500 for every bulk-loaded record."""
    with psycopg.connect(config.DATABASE_URL) as conn:
        row = conn.execute("SELECT record_id FROM source_records WHERE record_id LIKE 'R%' "
                           "ORDER BY jsonb_typeof(raw_payload) DESC LIMIT 1").fetchone()
    if row is None:
        pytest.skip("no bulk-loaded records in this database")
    r = client.get(f"/api/v1/records/{row[0]}")
    assert r.status_code == 200 and isinstance(r.json()["raw_payload"], dict)
