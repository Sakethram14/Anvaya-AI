# Data model

## Why PostgreSQL

We chose the store by the queries the system actually runs:

| Access pattern | Frequency | What it needs | PostgreSQL feature |
|---|---|---|---|
| Find records sharing a blocking key (8 passes) with a per-pass cap | every match/ingest, 10–30 keys per record | exact lookup on (type, value), at most cap+1 rows per key | composite B-tree, index-only scan, `LATERAL … LIMIT cap+1` |
| Find records with a similar full name | every `/match` | fuzzy string search | `pg_trgm` GIN index in the same database |
| Attach a record to exactly one entity; merge two entities | every ingest / review | uniqueness, foreign keys, atomic multi-table writes | primary keys, FKs, transactions |
| Trace why a record is in an entity | audits, reviews | joins across records, links, audit events | relational joins |

**Why not a document store (MongoDB):** records have a fixed, small set of fields, and the guarantees we need (one entity per record, no duplicate source records, review pairs in canonical order) are relational constraints. In a document store they would move into application code. Variable raw formats are still kept as **JSONB** in `source_records.raw_payload`.

**Why not a key-value store (Redis):** no query needs sub-millisecond caching. Indexed lookups already take 0.01–0.1 ms, and a second system would add consistency work for no gain.

## Tables (migration 001)

| Table | Rows (loaded) | Purpose | Key constraints |
|---|---:|---|---|
| `source_systems` | 5 | allowed sources | code format CHECK; a new source is an INSERT |
| `source_records` | 209,347 | raw records as received (JSONB) | PK; FK to source; **UNIQUE (source_system, source_record_id)** = idempotent ingestion; **immutable** (trigger blocks UPDATE/DELETE) |
| `normalized_records` | 209,347 | derived, versioned matching fields | CHECKs: lowercase name, DOB from 1900 to today (+1 day), birth year likewise (migration 004 removed the hard-coded 2026), gender ∈ {M,F,O,U}, phone `^[0-9]{10}$`, PIN `^[1-9][0-9]{5}$`, insurance `^[A-Z0-9]{3,10}$`, email format |
| `blocking_keys` | ~2.1M | inverted index for blocking | key_type ∈ 8 passes (allow-list; migration 005 added two); FK to record |
| `patient_entities` | ~81k | entity registry | status ∈ {active, merged}; `merged_into` set iff merged; no self-merge |
| `entity_links` | 209,347 | **exactly one entity per record** (record_id is the PK) | score 0–1; decided_by ∈ {model, review, singleton}; model version stored |
| `review_queue` | ~12k | uncertain pairs with reason | `record_a < record_b` (no mirrored duplicates); UNIQUE pair; resolved_at set iff not pending |
| `audit_events` | grows | create / attach / merge / detach / review decisions | action CHECK |

**Lean schema:** there are no speculative columns, and ground truth is never stored in the database. `normalized_records` is kept separate from `source_records` because it is *derived*: it carries `normalization_version` and can be rebuilt, while raw records stay immutable.

The constraints earned their place during the build. The CHECKs on `birth_year` and `dob` rejected two generator bugs during bulk load: children born after the last record date, which produced negative ages, and a DOB year typo that produced a future date. That is how we found and fixed both (see AI_USAGE.md).

## Indexes (migration 002), with evidence

Each index exists because of a query the system runs. `python -m scripts.benchmark` drops each index, runs `EXPLAIN (ANALYZE, BUFFERS)` with a common and a rare parameter taken from the data, recreates the index, runs `VACUUM ANALYZE`, and explains again. All plans are in `reports/query_plans/`.

| Index | Query | Caller | Before | After | Buffers |
|---|---|---|---|---|---|
| `bk_lookup` UNIQUE (key_type, key_value, record_id) | `WHERE key_type = $1 AND key_value = ANY($2)` | blocking in `/match`, `/records`, `/batches` (inside the capped `LATERAL`) | Parallel Seq Scan, 95–127 ms | **Index Only Scan**, 0.019–0.046 ms | 15,468 → 4–5 |
| `nr_name_trgm` GIN (full_name_norm gin_trgm_ops) | `WHERE full_name_norm % $1 ORDER BY similarity DESC LIMIT 50` | fuzzy pass B5 (only when the key passes find < 5 candidates) | Parallel Seq Scan, 268–313 ms | **Bitmap Index Scan**, 21.6 ms (rare name) / 87.9 ms (most common name) | 4,771 → 2,280 / 4,747 |
| `el_entity` (entity_id) | `WHERE entity_id = $1` | `/entities/{id}/records`, `members_batch` on every decision | Parallel Seq Scan, 12–20 ms | **Index Scan**, 0.017–0.025 ms | 1,957 → 4 |
| `rq_pending` partial (created_at, review_id) WHERE status='pending' | `WHERE status='pending' ORDER BY created_at, review_id LIMIT 50` | `GET /reviews` (default sort) | Seq Scan + sort, 4.2 ms | **Index Scan**, 0.025 ms | 91 → 3 |

Notes from the evidence:

- `bk_lookup` includes `record_id`, so lookups never touch the heap ("Heap Fetches: 0"). One index serves all eight passes, so adding a pass needs no new index.
- The trigram index helps much less for the most common name. Its trigrams match thousands of rows, so the bitmap heap scan reads almost as many pages as the sequential scan. That is why v2 runs the trigram pass only when the key passes found fewer than five candidates, which took ingestion from about 60 ms to 23–26 ms per record through PostgreSQL.
- We first planned `rq_pending` as an index to reject: with about 6k review rows the sequential scan is only 4 ms. The measurement showed a 170× improvement on a table that only grows, so we adopted it. The score-sorted and reason-filtered review views are not indexed; they sort a few thousand pending rows, and need an index only if the queue grows by orders of magnitude. The unique constraint on `(source_system, source_record_id)` already provides the idempotency lookup index, so no extra index was added for it.
- No index on `email`: no query filters on it yet.

## Concurrency and integrity

Every write path is a transaction, with READ COMMITTED isolation and explicit locks:

| Path | Locks, in order | Guarantees |
|---|---|---|
| Ingest one record | `pg_advisory_xact_lock` on each of the record's blocking keys and its `(source, id)`, sorted by lock id; then `FOR SHARE` on the target entity, following `merged_into` | Two records of one person arriving together are decided one after the other, so the second attaches to the first. A link never points at a merged entity. The same source record twice gives one row |
| Review accept (merge) | review row `FOR UPDATE`; both entity rows `FOR UPDATE` in ID order; then a re-check that the links did not move | Waits for in-flight attaches to either entity, then moves their links too. The **older** entity (created_at, then ID) survives, so a new `E-A…` API entity can never replace an old `E-R…` one |
| Detach (split) | the record's entity `FOR UPDATE` | The entity cannot be merged while a record leaves it |

Lock order is always advisory keys → entity rows, and entity rows in ID order, so no two transactions can wait on each other in a cycle. A test drives two real threads into the same person at the same moment (`tests/test_store_v2.py`).

**Reads stay cheap.** Candidate retrieval applies each pass's cap in SQL (`LATERAL … LIMIT cap + 1`), so an oversized block costs at most cap+1 index entries, not the whole block over the wire. An oversized block is refined in SQL by PIN region or birth year. The members of all candidate entities are fetched in one query (`members_batch`), not one query per entity.

## Migrations

| Migration | Change |
|---|---|
| 001 | core schema, immutability trigger, constraints |
| 002 | the four indexes below |
| 003 | kickoff placeholder: fifth source (`INSERT` into `source_systems`) and its extra field (`email`, nullable, CHECKed) |
| 004 | date bounds that move with the calendar (`CURRENT_DATE + 1`), and the `detach` audit action |
| 005 | allow-list for the two v2 blocking passes (`init_surname`, `email`) |

All are additive: no table rewrite, existing rows already valid.

## Kickoff data-layer change (migration 003)

Migration 003 is a **placeholder** for the kickoff announcement. It shows the pattern: the fifth source and its extra field are added without a rewrite.

```sql
INSERT INTO source_systems (code, description) VALUES ('tpa', '...');          -- new source: a row
ALTER TABLE normalized_records ADD COLUMN IF NOT EXISTS email TEXT CHECK (...); -- new field: nullable column
```

The raw value always stays in `raw_payload`. Existing rows, indexes and queries are untouched. A new query pattern gets an index only after `EXPLAIN` shows a sequential scan on the loaded tables. Migrations are applied once each and recorded in `schema_migrations` (`python -m src.db.migrate`).

## Partitioning (design, not implemented)

| Option | Speeds up | Slows down / costs |
|---|---|---|
| LIST by `source_system` on `source_records` and `normalized_records` | source-specific maintenance, reloading or archiving one source; pruning for per-source queries | Blocking is cross-source by nature, so every candidate lookup touches every partition. PKs and unique keys must include the partition key: `(source_system, record_id)`, and FKs must follow |
| HASH by blocking key on `blocking_keys` | parallel scans of one pass, smaller per-partition indexes | A record's keys land in different partitions. Retrieval still hits the right partition per key, but bulk rebuilds touch all |
| RANGE by `ingested_at` month on `audit_events` | cheap archiving of old audit history (detach partition) | queries across all history |

At 200k records the indexed tables answer in well under a millisecond, so partitioning would add complexity without a measured benefit. We would revisit it at about 50M records, starting with the audit table (pure append, time-based archiving) and `source_records` by source.
