-- 002_indexes: every index here is used by a named query; before/after plans are in
-- reports/query_plans/ (regenerate with: python -m scripts.benchmark).

-- Candidate retrieval for blocking passes (batch rebuild, /match, /records, /batches):
--   SELECT record_id FROM blocking_keys WHERE key_type = $1 AND key_value = ANY($2)
-- Covers record_id, so lookups are index-only scans.
CREATE UNIQUE INDEX IF NOT EXISTS bk_lookup ON blocking_keys (key_type, key_value, record_id);

-- Fuzzy-name pass B5 (/match):  WHERE full_name_norm % $1 ORDER BY similarity(...) DESC
CREATE INDEX IF NOT EXISTS nr_name_trgm ON normalized_records USING GIN (full_name_norm gin_trgm_ops);

-- Members of an entity (GET /entities/{id}/records, cluster summary on incremental attach):
--   SELECT record_id FROM entity_links WHERE entity_id = $1
CREATE INDEX IF NOT EXISTS el_entity ON entity_links (entity_id);

-- Oldest pending review cases (GET /reviews). Partial: resolved cases are never scanned.
--   SELECT ... FROM review_queue WHERE status = 'pending' ORDER BY created_at, review_id LIMIT $1
CREATE INDEX IF NOT EXISTS rq_pending ON review_queue (created_at, review_id) WHERE status = 'pending';
