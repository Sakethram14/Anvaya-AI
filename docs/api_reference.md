# API reference

Interactive OpenAPI docs: **http://localhost:8000/docs** (schema at `/openapi.json`).
All bodies are JSON.

**Status codes:** validation errors return **422**. Anything the database rejects as invalid data also returns **422**, never a 500. A database outage returns **503**. Unknown IDs return **404**, conflicting actions **409**, a missing or wrong API key **401**, and too many requests **429** (with `Retry-After`).

## Security (optional, off by default)

| Variable | Effect |
|---|---|
| `API_KEY` | Every `/api/v1/*` call needs `X-API-Key: <key>` (constant-time compare). `/health`, `/version` and `/docs` stay open |
| `RATE_LIMIT_PER_MINUTE` | Sliding one-minute limit per API key, or per client IP without a key. It is in-process, so each worker enforces its own limit; put a gateway in front for a global one |
| `CORS_ORIGINS` | Comma-separated origins allowed to call the API from a browser front end |

## Record input (`PatientRecordIn`)

| Field | Type | Notes |
|---|---|---|
| `source_system` | string, required | must exist in `source_systems` (hospital, clinic, lab, pharmacy, tpa), otherwise 422 |
| `source_record_id` | string, required | ID in the source system. `(source_system, source_record_id)` is idempotent |
| `full_name` | string | any order; honorifics and initials allowed |
| `date_of_birth` | string | `YYYY-MM-DD`, `DD/MM/YYYY`, `DD-MM-YYYY`, `MM-DD-YYYY`, `MM/DD/YYYY`, `DD-Mon-YYYY`, `DD Mon YYYY`, `DD.MM.YYYY`. The source's own format is tried first (lab: month first; pharmacy: day first). An ambiguous numeric date keeps both readings. Impossible dates (before 1900, in the future, after `record_date`) are ignored |
| `age` | int 0–120 | used when DOB is unknown |
| `gender`, `phone`, `address`, `insurance_partial` | string | phone in any Indian format (`+91 …`, spaces, dashes) |
| `pincode` | string ≤ 20 | **lenient**: `" 600 040 "` → `600040`. An invalid value is ignored, and a PIN written in the address is used instead |
| `email` | string ≤ 120 | **lenient**: a malformed email is ignored for matching (the raw value is kept) |
| `record_date` | date | defaults to today; sets the arrival order in batches |

At least one of `full_name`, `phone`, `date_of_birth` or `insurance_partial` is required. Unknown fields are rejected.

## Endpoints

### `GET /health` · `GET /version`
`/health` returns `200 {"status":"ok","database":"ok"}`, or `503` when the database is unreachable.
`/version` returns `{"commit_sha", "model_version": "lgbm_v2", "normalization_version", "thresholds": {"t_merge", "t_review"}}`.

### `POST /api/v1/match?limit=10`: likely matches (read-only)
This does **one** candidate search over the blocking passes plus trigram names, with one scoring pass. It returns the ranked candidates with field-level evidence **and** the decision that `POST /records` would take for this record. Both come from the same scores, so they cannot contradict each other.

If this `(source_system, source_record_id)` is already stored, the decision is `existing` and the stored copy is **not** offered as its own match. Evidence fields are `null` when a value is missing on one side, which is different from a disagreement.

```json
{"would_decide": {"record_id": "(not stored)", "entity_id": "E-R0002875", "action": "attach",
                  "score": 0.9966, "reason": "matched R0073355 with score 0.997", "reviews": [],
                  "model_version": "lgbm_v2"},
 "candidates": [{"record_id": "R0073355", "entity_id": "E-R0002875", "source_system": "hospital",
                 "full_name": "ananya mukherjee", "score": 0.9966,
                 "evidence": {"name_similarity": 0.64, "token_set_similarity": 1.0, "dob_exact": 1.0,
                              "phone_exact": null, "address_similarity": null, "pincode_match": null,
                              "insurance_distance": null, "gender_agree": null, "email_exact": null,
                              "rule_reason": "date of birth and name agree"}}]}
```

### `POST /api/v1/records`: ingest one record
One transaction. It takes advisory locks on the record's blocking keys first, so concurrent records of the same person are decided one after the other. Then it decides, and writes the source record, normalised row, blocking keys, entity link (to the surviving entity if the target was just merged), review cases and audit event.
- **201** with `action` `attach` or `new_entity`. `reviews` lists the uncertain alternatives queued.
- **200** with `action: "existing"` if this source record was already ingested.

### `POST /api/v1/batches`: late-arriving batch (max 1,000)
Records are processed in `record_date` order (undated last), each in its own transaction, against existing entities **and** earlier records of the same batch. Returns `{"decisions": [...], "counts": {...}}`. Each decision echoes the input's `source_system` and `source_record_id` (v2.1), so a batch row can be matched to its decision even though the batch is processed in date order.

### `GET /api/v1/records/{record_id}`
One stored record: `raw_payload` exactly as received, the normalised fields (`full_name_norm`, `name_tokens`, `dob`, `dob_alt`, `birth_year`, `gender`, `phone`, `pincode`, `address_norm`, `insurance_partial`, `email`), and its current `entity_id`, `match_score`, `decided_by` and `model_version`.

### `POST /api/v1/records/{record_id}/detach`: manual split (unmerge)
Body `{"reason": "..."}`. Moves one wrongly linked record into a new entity of its own. The old entity keeps its ID and its other records, and an audit event `detach` is written. Returns **409** if the record is already alone.

### `GET /api/v1/entities/{entity_id}/records`
An entity and its records. A **merged** entity ID resolves through any chain of merges to the surviving entity, whose records are returned (`status: "merged"`, `merged_into: <survivor>`).

### `GET /api/v1/reviews`
| Query | Default | |
|---|---|---|
| `status` | `pending` | `pending`, `accepted` or `rejected` |
| `reason` | – | exact reason, e.g. `possible twins: same date of birth, different given name` |
| `min_score`, `max_score` | – | 0–1 |
| `sort` | `oldest` | `oldest`, `score_desc` or `score_asc` |
| `limit` | 50 | 1–500 |

Each case carries `record_a_summary` and `record_b_summary` (source, name, DOB, birth year, gender, phone, PIN, insurance, email, current entity), so a reviewer can compare the two records side by side without extra calls.

### `GET /api/v1/reviews/reasons`
Pending cases per reason, for triage. On the sealed sets, "possible twins" and "another strong entity" cases are true matches about half the time, while "dates of birth disagree" cases are about 10% true.

### `PATCH /api/v1/reviews/{review_id}`: body `{"decision": "accept" | "reject"}`
`accept` locks both entities, then merges them. The **older** entity (by `created_at`, then ID) survives, and the other is marked `merged` with `merged_into` set. `reject` closes the case. A closed case returns **409**.

## Logging
Every decision is one JSON line:
```json
{"ts": "...", "level": "INFO", "logger": "anvaya.api", "event": "decision", "record_id": "A068c47b48375",
 "source": "tpa", "entity_id": "E-R0002875", "action": "attach", "score": 0.9966,
 "reason": "matched R0053491 with score 0.997", "reviews": 0, "model_version": "lgbm_v2"}
```
Inputs rejected by the database are logged as `db_rejected_input`, with the constraint name. Merges, splits and review decisions are logged too.
