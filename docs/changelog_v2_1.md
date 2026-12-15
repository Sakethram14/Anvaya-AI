# v2.1 changelog: deep check of the backend and the reviewer console

Found by running the API against the fully loaded database and driving every console screen in a headless browser. Each item lists the fix and what guards it.

## Backend
| Finding | Fix | Guard |
|---|---|---|
| `GET /api/v1/records/{id}` returned **500 for every bulk-loaded record** (about 201k of 209k). `scripts/load.py` passed `json.dumps(raw)` to a COPY column typed `jsonb`, so each payload was stored as a JSON *string* holding the object, and the `dict` response model rejected it | The loader passes the dict. The API unwraps old string payloads on read (source records are immutable, so history is not rewritten). Migration **006** adds `CHECK (jsonb_typeof(raw_payload) = 'object') NOT VALID`, which blocks new bad rows without touching old ones | `test_record_detail_returns_payload_object_for_bulk_loaded_records`, `test_bulk_loader_writes_payload_objects`, `test_raw_payload_must_be_an_object` |
| `/match` computed `email_exact` evidence and then dropped it: the `Evidence` response model did not declare the field (the API reference already showed it) | Field added | `test_match_evidence_documents_email`, `test_match_returns_email_evidence` |
| `test_detach_endpoint` and `test_concurrent_ingest_of_the_same_person_creates_one_entity` became flaky once the test database held many earlier runs: every run used the same date of birth and surname, so the "new" records could attach to an older test entity | Unique date of birth per run. The detach test skips unless it really built a fresh two-record entity; the concurrency test asserts the real invariant (both records in one entity) | 8/8 consecutive passes on a database with many earlier runs |
| Batch decisions came back in `record_date` order with only internal record IDs, so a caller could not tell which input row produced which decision | Every decision echoes `source_system` and `source_record_id` (additive, optional fields) | `test_batch_and_reviews_endpoints` |

## Reviewer console
| Finding | Fix |
|---|---|
| **Ctrl/Cmd+A (select all) accepted, that is merged, the focused review case, and Ctrl/Cmd+R (reload) rejected it.** Reproduced in a browser | Shortcuts ignore modifier keys, key repeat, text fields and open dialogs |
| A merge was sent immediately, with no undo (the backend has no one-step unmerge) | Every decision waits 5 seconds with an Undo button (and `U`). Leaving the screen sends a waiting decision |
| With `API_KEY` set and no key entered, the header said "DB Unreachable" and the overview "Degraded" while the database was fine | Health, version and review calls are checked separately. The header says "API key required" and links to the key dialog. "API unreachable" and "database unreachable" are distinct states |
| No URLs: reload lost the screen, Back left the app, nothing could be linked | History-API routes: `/reviews?reason=…`, `/match`, `/batch`, `/explorer/entity/:id`, `/explorer/record/:id` |
| Score colours used hard-coded 0.65 / 0.05 and 0.8 / 0.4 instead of the live thresholds, and scores showed as percentages next to 0–1 thresholds | Colours come from `GET /version`. Scores show on the 0–1 scale everywhere |
| Insurance distance bar assumed a cap of 6 (the backend caps at 3). Email evidence was not shown | Cap 3, shown as an edit count. Email evidence shown |
| Demo presets and the sample batch reused fixed source IDs, so a second demo run silently returned `existing` | Fresh source IDs on every preset or batch load |
| Dry-run results stayed on screen after the form changed | "The form changed after this dry run" warning with Run again |
| Explorer showed an error next to the previous, unrelated result. After a detach it reloaded whatever was typed in the search box. The lineage graph became unreadable for large entities | Data is cleared on error. Refresh uses the record or entity on screen. The graph shows at most 12 nodes (the table lists all) |
| Phone, email, address and insurance numbers were shown in clear everywhere, including the raw payload | Masked by default with a header "Show PII" toggle. Match indicators still use the full values |
| API key kept in `localStorage` indefinitely | `sessionStorage` (cleared with the tab). Old stored keys are removed |
| Modals had no dialog role, no Escape and no focus handling. Form labels were not linked to inputs. Clickable cards and graph nodes were mouse-only. No visible focus ring | Accessible `Modal` (role, labelled, Escape, focus trap, focus return). `htmlFor` / `id` on every form field. Buttons for clickable items, keyboard-operable graph nodes, `:focus-visible` ring, skip link, reduced-motion support |
| Review score filters fired a request on every keystroke and accepted out-of-range values | Debounced, validated (0–1, min ≤ max) |
| Footer linked to a hard-coded `http://127.0.0.1:8000/docs` | `/docs` and `/openapi.json` are proxied |
| `record_date` defaulted to the UTC date (yesterday in India before 05:30) | Local date |
| No lint step | `npm run lint` (ESLint 9 with the React hooks rules); clean |
| Header wrapped to two rows at 1440 px. A favicon request returned 404 | One row. Inline favicon |
| With Docker Compose the console was not served at all: it needed a separate `npm run dev`, and when that stopped the page said "API unreachable" while the API was healthy | New `web` service (nginx, http://localhost:8080) serves the console and forwards API calls to `api`; it starts at once and waits for the API. The status now names the failing hop: "Console server offline" (the page's own server is gone), "API unreachable" (server up, API not), "Database unreachable". `frontend/node_modules` is kept out of Docker images |

## External review (second pass)
Each claim was checked against the code and, where it can run, reproduced.

| Claim | Verdict | Fix | Guard |
|---|---|---|---|
| `Evidence` drops `email_exact` | Real | Already fixed above | `test_match_returns_email_evidence` |
| Rate limit bypassed with made-up `X-API-Key` values when `API_KEY` is unset | Real: the bucket was keyed on whatever header the caller sent | Keyed on the API key only when keys are enforced, otherwise on the client address | `test_rate_limit_cannot_be_bypassed_with_made_up_api_keys`, `test_rate_limit_is_per_key_when_keys_are_enforced` |
| `init_surname` records take disjoint advisory locks | Real, narrow: only when the two records share no other key (no phone, DOB year, PIN or insurance in common) | `lock_keys()` locks the asymmetric key without its `i:`/`f:` role | `test_records_linked_only_by_the_asymmetric_pass_share_a_lock` |
| `detach_record` reads the link before locking | Real: a merge committed while detach waited gave a wrong 409 "already alone" (no data damage) | Re-read the link after the lock and retry on the surviving entity, as `resolve_review` does | `test_detach_waiting_on_a_merge_follows_the_record_to_the_survivor` (two real connections) |
| Batch skips oversized `init_surname` blocks, incremental refines them | Real inconsistency | **Not changed before the freeze**: it alters training pairs, so it needs a retrain and new sealed-set predictions. Documented in limitations.md | n/a |
| Unicode digits pass `normalize_phone` and fail the DB CHECK | Real, and also for PIN codes (field and address). Insurance digits were silently dropped and Devanagari dates did not parse | Every Unicode decimal digit is converted to 0–9 before phone, PIN, address, insurance and DOB handling, so such records now match instead of failing. Output on all 209,347 dataset records is byte-identical (same hash before and after), so the model and results are unaffected | `test_non_ascii_digits_are_converted_not_passed_to_the_database`, `test_devanagari_phone_is_ingested_not_rejected` |
| `make predict` lacks `--set`; `make evaluate` comment wrong | Real: `make predict` (and so `make all`) failed | `SET ?= holdout`, passed to both targets (`make evaluate SET=test`) | `make -n predict` |
| `rule_reason` disagrees with `rule_decisions` | Real: it could show "insurance number and name agree" when the rules say no | Same vetoes (including birth year) and conditions as `rule_decisions` | `test_rule_reason_is_positive_exactly_when_the_rules_match` (4,000 random feature rows, NaNs included) |
| Read skew in `GET /entities/{id}/records` | Real, cosmetic and rare | The three reads run in one `REPEATABLE READ, READ ONLY` transaction | existing entity API tests |
