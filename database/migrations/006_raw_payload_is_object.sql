-- 006: raw_payload must be a JSON object.
-- Before v2.1 the bulk loader double-encoded payloads (a JSON string holding the object), which
-- made GET /api/v1/records/{id} fail for every bulk-loaded record. The loader is fixed and the API
-- unwraps old rows on read. source_records is immutable, so old rows are not rewritten:
-- NOT VALID enforces the rule for every new row without touching existing ones.
ALTER TABLE source_records
    ADD CONSTRAINT source_records_raw_payload_is_object
    CHECK (jsonb_typeof(raw_payload) = 'object') NOT VALID;
