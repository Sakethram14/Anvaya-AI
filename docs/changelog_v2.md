# v2 changelog: review findings and how each was fixed

Each item lists the fix and the regression test that guards it. Results before and after are in [evaluation.md](evaluation.md).

## Before any v2 modelling
| Item | Fix |
|---|---|
| v2 is designed from v1's test-set error analysis, so that test set is no longer clean | A **fresh holdout** (41,000 records) was carved out by household from the never-evaluated history partition and **sealed first**: `data/splits/holdout_v2.csv`, a salted hash with no RNG draw, so v1 files stay byte-identical, added to `MANIFEST.sha256`. Its labels are refused like test labels, and it is excluded from name statistics |

## P0: correctness and runtime
| Finding | Fix | Test |
|---|---|---|
| `normalize_dob` decided "numeric?" from the format *list*, so API dates never got `dob_alt` | `parse_date_format` returns the format that matched, and only a matched numeric day+month format yields `dob_alt` | `test_api_ambiguous_numeric_dob_keeps_swapped_reading`, `test_api_month_name_dob_has_no_swapped_reading` |
| The API lacked the lab's `MM-DD-YYYY` | Added (with `MM/DD/YYYY`, `DD Mon YYYY`, `DD.MM.YYYY`). The **sending source's own format is tried first** (`SOURCE_DOB_FORMATS`) | `test_api_parses_lab_month_first_dates` |
| An invalid email gave a 500 (DB CHECK) | `normalize_email` applies the same rule as the DB. Invalid emails are ignored for matching and kept raw | `test_email_is_validated_like_the_database`, `test_bad_email_and_dirty_pincode_do_not_crash` |
| A hard-coded 2026 date bound (time bomb) | Bounds come from today in code; migration **004** uses `CURRENT_DATE + 1` | `test_no_hard_coded_2026_upper_bound`, `test_future_dob_is_still_rejected` |
| Dirty PINs rejected a valid record with 422 | `pincode` accepts any string ≤ 20. `normalize_pincode` cleans it, otherwise falls back to a PIN in the address | `test_dirty_pincodes_normalise_instead_of_failing`, `test_pincode_falls_back_to_the_address` |
| Any database CHECK or data error could still surface as a 500 | Global handler: `IntegrityError` / `DataError` → **422** with the constraint name, plus a `db_rejected_input` log line | exercised by the API tests (e.g. the new blocking passes before migration 005 returned 422, not 500) |
| Race: decide outside the transaction, so split-brain entities and links to merged entities | `IncrementalResolver.ingest` runs decide + save in **one transaction** after **advisory locks on the record's blocking keys** (sorted). Attach locks the target `FOR SHARE` and follows `merged_into` | `test_concurrent_ingest_of_the_same_person_creates_one_entity` (two real threads), `test_attach_to_a_merged_entity_follows_merged_into` |
| A merge kept the lexicographically smaller ID, so `E-A…` replaced older `E-R…` | `resolve_review` locks both entities `FOR UPDATE` before moving links, re-checks them, and keeps the **older** entity (created_at, then ID) | `test_review_merge_keeps_the_older_entity_not_the_smaller_string` |
| Merged entity IDs showed no records | `GET /entities/{id}/records` follows the `merged_into` chain (recursive CTE) | `test_merged_entity_id_resolves_to_survivor` |
| `/match` did the work twice, could contradict itself, and offered a record as its own match | `IncrementalResolver.evaluate()` does **one** candidate search and scoring pass for both the decision and the list. A stored record is excluded from its own candidates | `test_match_is_consistent_and_excludes_the_record_itself` |
| `r.record_date or 0` in batch sorting | `r.record_date or dt.date.min`, undated last | API batch test |

## P1: usability, performance, review queue
| Finding | Fix | Test |
|---|---|---|
| Reviewers could not see the records being compared | `GET /api/v1/records/{id}` (raw, normalised, entity). Reviews embed `record_a_summary` / `record_b_summary` and filter by status, reason and score range, with sorting. `GET /reviews/reasons` gives triage counts. **`POST /records/{id}/detach`** splits a wrongly linked record out (audited), and the runbook documents the merge procedure | `test_record_detail_and_404`, `test_reviews_have_summaries_and_filters`, `test_detach_endpoint`, `test_detach_moves_one_record_to_a_new_entity` |
| Oversized blocks were sent over the wire and filtered in Python | Per-pass caps applied **in SQL** with `LATERAL … LIMIT cap+1`; oversized blocks are refined in SQL | `test_oversized_blocks_never_cross_the_wire` |
| N+1: `members(eid)` per candidate entity | `Store.members_batch(entity_ids)`: one query per decision | `test_members_are_fetched_in_one_query` |
| Review-queue bloat (4.4% of test records) | One case per cluster pair; one band case per cluster/record; none after attaching; weak "known genders differ" (< 0.90) dropped. `t_review` recalibrated on a 1% budget plus a band-precision floor. **Result: 2.9% of records.** The precision floor did not transfer from the small dev set; see evaluation.md | `test_batch_queues_at_most_one_band_item_per_cluster`, `test_weak_gender_conflicts_are_not_queued` |

## P2: ML pipeline and architecture
| Finding | Fix | Test |
|---|---|---|
| Production code imported the generator's vocabulary (circular evaluation) | `src/normalization/dictionaries.py`: broader, independent real-world tables (honorifics, ~50 address abbreviations, ~35 city renames, nicknames, optional name tokens). Nothing outside `src/data_generation` imports the generator | `test_production_code_does_not_import_the_generator`, `test_dictionaries_cover_the_generators_noise`, `test_broader_address_and_city_tables` |
| The fifth source's email was unused | `email` blocking pass (B9) and `email_exact` feature; migration **005** | `test_email_blocking_and_feature` |
| Common-name false merges | `NameStats` (token and whole-name document frequency over reference partitions only) gives the `shared_token_idf` and `name_commonness` features | `test_common_names_carry_less_weight` |
| Missed "rahul b" ↔ "rahul banerjee" pairs | Asymmetric **initial→surname** pass (B8): `i:` keys meet only `f:` keys, so two full names never pair through it. Blocking recall 98.8% → 99.4% on dev | `test_initial_surname_pass_links_abbreviated_surname` |
| A static global cap broke recall as the DB grew | **Per-pass caps** (`PASS_CAPS`) plus **refinement** of oversized blocks by PIN region or birth year (`REFINE_BY`), identical in memory and in SQL | `test_oversized_block_is_refined_not_dropped` |
| Pairwise F1 can hide small-cluster errors | **B-cubed** precision, recall and F1 plus **entity accuracy** in every report | `test_bcubed_matches_hand_computed_example` |

## P3: hygiene and security
| Finding | Fix |
|---|---|
| Optional API protection | `API_KEY` (constant-time `X-API-Key` check on `/api/v1/*`), `RATE_LIMIT_PER_MINUTE` (sliding window, 429 + `Retry-After`), `CORS_ORIGINS` for a front end: `test_api_key_and_rate_limit` |
| Submission placeholders | The README team table and AI_USAGE.md still need the team's own names, handles and tools. Only the team can fill these in truthfully |
