# Architecture

A **modular monolith**: one Python codebase with small modules behind stable functions. The same normalise → block → score → group code runs in the batch scripts and behind the API, so offline results describe what the API does.

```
 hospital.csv  clinic.csv  lab.csv  pharmacy.csv  tpa.csv (5th source)
      │            │          │          │            │
      └────────────┴── src/adapters (one class per source format) ──┘
                              │ ParsedRecord
                     src/normalization  ── names → tokens, phonetic keys, nickname forms
                              │ NormRecord     DOB (+swapped reading), phone, PIN, address, email
                              │                (reference tables in dictionaries.py, not the generator)
                     src/blocking  ─────── 8 key passes, per-pass caps, refined big blocks
                              │
                     src/features ──────── 21 features per pair (incl. name rarity, email)
                              │
                     src/models ────────── rule baseline (Level 1) · LightGBM (Level 2)
                              │ pair scores
                     src/resolution ────── conflict-aware union-find (batch)
                              │            incremental resolver (late records, API)
               ┌──────────────┴───────────────┐
        entities + review queue         src/evaluation (only reader of ground truth)
               │
     PostgreSQL (src/db) ◄──── FastAPI (app/) : /match /records /batches /entities /reviews
```

## Modules

| Module | Responsibility | Key entry points |
|---|---|---|
| `src/data_generation` | seeded synthetic population, households, twins, source formats, noise tags | `Generator.run` |
| `src/adapters` | parse each source's format into one `ParsedRecord`; adding a source = one class | `get_adapter(source).parse(row)` |
| `src/normalization` | comparable fields; keeps ambiguity (two DOB readings) instead of guessing; reference dictionaries independent of the generator | `normalize`, `phonetic`, `from_db`, `dictionaries` |
| `src/blocking` | key generation (8 passes, per-pass caps, refinement of oversized blocks) and in-memory candidate pairs (integer-coded, numpy) | `blocking_keys`, `lookup_keys`, `candidate_pairs` |
| `src/features` | 21 pair features, NaN for "unknown"; name-frequency statistics from the reference corpus | `pair_features`, `NameStats` |
| `src/models` | rule baseline; LightGBM training, persistence and scoring | `rule_decisions`, `Scorer` |
| `src/resolution` | union-find, conflict rules, batch grouping, incremental resolver with pluggable store | `resolve`, `IncrementalResolver` |
| `src/db` | migrations, PostgreSQL store: locking, merges, splits, reviews | `migrate`, `PgStore` |
| `src/evaluation` | the only code that reads `data/truth`: pairwise, B-cubed, oracle review, error analysis | `pairwise_scores`, `error_analysis` |
| `app` | FastAPI: validation, decision logging, optional API key / rate limit / CORS, health and version | `app.main:app` |

## Key design decisions

| Decision | Choice | Why |
|---|---|---|
| Name handling | token lists, no forced first/last name | Indian names: initials first, father's name as surname, swapped order |
| Phonetic key | own consonant-skeleton key with transliteration rules | Soundex and Metaphone miss Srinivas/Sreenivas, Lakshmi/Laxmi, Mohammed/Muhammad |
| Blocking | eight key passes in one `blocking_keys` table, a cap per pass, oversized blocks refined by PIN region or birth year | Each pass recovers what the others miss (99.4% recall vs 78.6% for one pass). One composite index serves all passes. Refinement keeps recall from decaying as the database grows, which a single global cap did not |
| Initial pass | asymmetric keys: a written initial (`i:`) only meets a full token with that first letter (`f:`) | Catches "rahul b" ↔ "rahul banerjee" without pairing every two full names |
| Reference data | `src/normalization/dictionaries.py`, written independently of the generator; a test checks it *covers* the generator's noise | Rules tuned to the generator's exact vocabulary would make evaluation circular |
| Matcher | LightGBM on 21 features | Learns interactions such as "same DOB and phone but different given name = twin"; rule baseline kept for comparison |
| Grouping | confidence-ordered union-find with cluster-level conflict rules | Naive transitive closure over-merges (precision 0.975 vs 0.996 on dev; twins kept apart 79.6% vs 95.9%) |
| Review policy | review = strong pair blocked by a conflict, or conflict-free pair in [0.05, 0.65); one case per cluster pair, one band case per cluster/record, none after attaching; weak gender conflicts dropped | Uncertain pairs are not merged (precision first). The queue is a third smaller than v1's |
| Incremental | same resolver over a `Store` interface: `InMemoryStore` (evaluation) and `PgStore` (API) | One implementation; `evaluate()` serves both `/match` and ingestion, so they never disagree |
| Concurrency | ingest = one transaction under advisory locks on the record's blocking keys; attach locks the target entity FOR SHARE and follows `merged_into`; merge locks both entities FOR UPDATE before moving links | No split entities from simultaneous arrivals, no links to merged entities, no deadlocks (locks taken in a fixed order) |
| Entity IDs | `E-<smallest record id in the cluster>`, never renamed when records attach; on merge the **older** entity (created_at, then ID) survives | Stable IDs for downstream systems |
| Truth isolation | only `src/evaluation` reads `data/truth`; test labels need `allow_test=True` | Leakage is impossible by construction and checked by a test |

## Data flow on the day of evaluation

1. `scripts.generate_data`: deterministic data, verified against `data/MANIFEST.sha256`.
2. `scripts.train`: name statistics from the reference partitions, features on dev_train and dev_val, LightGBM trained on dev_train, thresholds tuned on dev_val, giving `models/lgbm_v2.{txt,json}` and `models/name_stats.json`.
3. `scripts.ablations`: comparisons on dev_val only.
4. `scripts.predict --set holdout|test` (once each): base records in batch, then the late 10% linked incrementally, giving `predictions/`.
5. `scripts.evaluate --set holdout|test`: scores committed predictions against regenerated truth.

The database path (`scripts.load`, `scripts.run_incremental`, `app`) uses the committed model and never reads truth.
