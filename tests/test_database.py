"""Database constraints. Runs against DATABASE_URL in a transaction that is rolled back."""

import json

import psycopg
import pytest

from src import config
from tests.conftest import requires_db

pytestmark = requires_db


@pytest.fixture
def conn():
    with psycopg.connect(config.DATABASE_URL) as c:
        yield c
        c.rollback()


def insert_source(conn, rid, srid="T-1", source="hospital"):
    conn.execute("""INSERT INTO source_records (record_id, source_system, source_record_id, raw_payload)
                    VALUES (%s, %s, %s, %s)""", (rid, source, srid, json.dumps({"t": 1})))


def test_source_records_are_immutable(conn):
    insert_source(conn, "A0000000000a1")
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE source_records SET record_date = '2026-01-01' WHERE record_id = %s",
                     ("A0000000000a1",))


def test_duplicate_source_record_rejected(conn):
    insert_source(conn, "A0000000000a2", "DUP-1")
    with pytest.raises(psycopg.errors.UniqueViolation):
        insert_source(conn, "A0000000000a3", "DUP-1")


def test_unknown_source_rejected(conn):
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        insert_source(conn, "A0000000000a4", "X-1", source="unknown_src")


def test_record_has_at_most_one_entity_link(conn):
    insert_source(conn, "A0000000000a5", "L-1")
    conn.execute("INSERT INTO patient_entities (entity_id) VALUES ('E-test-1'), ('E-test-2')")
    conn.execute("""INSERT INTO entity_links (record_id, entity_id, decided_by, model_version)
                    VALUES ('A0000000000a5', 'E-test-1', 'singleton', 'test')""")
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute("""INSERT INTO entity_links (record_id, entity_id, decided_by, model_version)
                        VALUES ('A0000000000a5', 'E-test-2', 'singleton', 'test')""")


def test_bad_normalised_values_fail_checks(conn):
    insert_source(conn, "A0000000000a6", "N-1")
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("""INSERT INTO normalized_records (record_id, phone, normalization_version)
                        VALUES ('A0000000000a6', '12345abcde', 'test')""")


def test_review_pairs_stored_in_canonical_order(conn):
    insert_source(conn, "A0000000000a7", "Q-1")
    insert_source(conn, "A0000000000a8", "Q-2")
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("""INSERT INTO review_queue (record_a, record_b, score, reason)
                        VALUES ('A0000000000a8', 'A0000000000a7', 0.5, 'test')""")


def test_raw_payload_must_be_an_object(conn):
    """Regression (v2.1): the bulk loader once stored payloads double-encoded as JSON strings."""
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("""INSERT INTO source_records (record_id, source_system, source_record_id, raw_payload)
                        VALUES ('A0000000000b1', 'hospital', 'S-1', to_jsonb('{"t": 1}'::text))""")


def test_bulk_loader_writes_payload_objects(conn):
    """The COPY path used by scripts/load.py must store a dict as a jsonb object."""
    with conn.cursor() as cur:
        with cur.copy("COPY source_records (record_id, source_system, source_record_id, raw_payload) "
                      "FROM STDIN") as cp:
            cp.set_types(["text", "text", "text", "jsonb"])
            cp.write_row(("A0000000000b2", "hospital", "S-2", {"first_name": "Asha"}))
    kind = conn.execute("SELECT jsonb_typeof(raw_payload) FROM source_records "
                        "WHERE record_id = 'A0000000000b2'").fetchone()[0]
    assert kind == "object"
