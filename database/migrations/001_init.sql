-- 001_init: core schema. Lean on purpose: only tables the system reads or writes.
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Allowed source systems. A new source is an INSERT here, not a schema change.
CREATE TABLE source_systems (
    code        TEXT PRIMARY KEY CHECK (code ~ '^[a-z][a-z0-9_]{1,30}$'),
    description TEXT NOT NULL
);
INSERT INTO source_systems (code, description) VALUES
    ('hospital', 'Hospital EHR: separate name fields, ISO dates'),
    ('clinic',   'Clinic registry: full name, DD/MM/YYYY, PIN inline in address'),
    ('lab',      'Diagnostic lab: initial-first names, MM-DD-YYYY, +91 phones'),
    ('pharmacy', 'Pharmacy billing: age instead of DOB, landmarks in locality');

-- Raw records exactly as received. Immutable (trigger below).
CREATE TABLE source_records (
    record_id        TEXT PRIMARY KEY CHECK (record_id ~ '^(R[0-9]{7}|A[0-9a-f]{12})$'),
    source_system    TEXT NOT NULL REFERENCES source_systems(code),
    source_record_id TEXT NOT NULL CHECK (length(source_record_id) BETWEEN 1 AND 64),
    raw_payload      JSONB NOT NULL,
    record_date      DATE,
    ingested_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source_system, source_record_id)          -- idempotent ingestion
);

CREATE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'source_records is immutable (record %)', OLD.record_id;
END $$;

CREATE TRIGGER source_records_immutable
    BEFORE UPDATE OR DELETE ON source_records
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- Derived, versioned fields used for matching (1:1 with source_records).
CREATE TABLE normalized_records (
    record_id          TEXT PRIMARY KEY REFERENCES source_records(record_id),
    full_name_norm     TEXT CHECK (full_name_norm IS NULL OR
                          (full_name_norm = lower(full_name_norm) AND length(full_name_norm) > 0)),
    name_tokens        TEXT[] NOT NULL DEFAULT '{}',
    dob                DATE CHECK (dob BETWEEN DATE '1900-01-01' AND DATE '2026-12-31'),
    dob_alt            DATE,
    dob_is_placeholder BOOLEAN NOT NULL DEFAULT false,
    birth_year         SMALLINT CHECK (birth_year BETWEEN 1900 AND 2026),
    gender             CHAR(1) NOT NULL DEFAULT 'U' CHECK (gender IN ('M', 'F', 'O', 'U')),
    phone              CHAR(10) CHECK (phone ~ '^[0-9]{10}$'),
    pincode            CHAR(6)  CHECK (pincode ~ '^[1-9][0-9]{5}$'),
    address_norm       TEXT,
    insurance_partial  TEXT CHECK (insurance_partial ~ '^[A-Z0-9]{3,10}$'),
    normalization_version TEXT NOT NULL
);

-- One row per (key type, key value, record): the inverted index used for blocking.
CREATE TABLE blocking_keys (
    key_type  TEXT NOT NULL CHECK (key_type IN
                ('phone', 'phon_year', 'dob_init', 'ins', 'pin_phon', 'name_pair')),
    key_value TEXT NOT NULL,
    record_id TEXT NOT NULL REFERENCES normalized_records(record_id)
);

CREATE TABLE patient_entities (
    entity_id   TEXT PRIMARY KEY CHECK (entity_id ~ '^E-'),
    status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'merged')),
    merged_into TEXT REFERENCES patient_entities(entity_id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((status = 'merged') = (merged_into IS NOT NULL)),
    CHECK (merged_into IS DISTINCT FROM entity_id)
);

-- Exactly one entity per record (record_id is the primary key).
CREATE TABLE entity_links (
    record_id     TEXT PRIMARY KEY REFERENCES source_records(record_id),
    entity_id     TEXT NOT NULL REFERENCES patient_entities(entity_id),
    match_score   REAL CHECK (match_score BETWEEN 0 AND 1),
    decided_by    TEXT NOT NULL CHECK (decided_by IN ('model', 'review', 'singleton')),
    model_version TEXT NOT NULL,
    assigned_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE review_queue (
    review_id   BIGSERIAL PRIMARY KEY,
    record_a    TEXT NOT NULL REFERENCES source_records(record_id),
    record_b    TEXT NOT NULL REFERENCES source_records(record_id),
    score       REAL NOT NULL CHECK (score BETWEEN 0 AND 1),
    reason      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'rejected')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at TIMESTAMPTZ,
    CHECK (record_a < record_b),                 -- one canonical order: no mirrored duplicates
    UNIQUE (record_a, record_b),
    CHECK ((status = 'pending') = (resolved_at IS NULL))
);

CREATE TABLE audit_events (
    event_id  BIGSERIAL PRIMARY KEY,
    entity_id TEXT,
    record_id TEXT,
    action    TEXT NOT NULL CHECK (action IN
                ('create', 'attach', 'merge', 'review_accept', 'review_reject', 'bulk_load')),
    details   JSONB,
    at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
