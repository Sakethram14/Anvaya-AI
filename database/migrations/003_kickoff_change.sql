-- 003_kickoff_change: the fifth source and its extra field, added without a rewrite.
-- PLACEHOLDER for the kickoff announcement: replace the source code, description and
-- extra field below with what is announced, keep the change additive.

-- New source = one INSERT into the lookup table (no CHECK constraint to edit).
INSERT INTO source_systems (code, description)
VALUES ('tpa', 'Insurance TPA claims desk: SURNAME, Given; DD-Mon-YYYY; extra field member_email')
ON CONFLICT (code) DO NOTHING;

-- Extra field = one nullable column with its own data-quality check.
-- The raw value is also always kept in source_records.raw_payload.
ALTER TABLE normalized_records
    ADD COLUMN IF NOT EXISTS email TEXT
    CHECK (email IS NULL OR email ~ '^[^@[:space:]]+@[^@[:space:]]+\.[a-z]{2,}$');
-- No index: no query filters on email yet. Add one only with EXPLAIN evidence.
