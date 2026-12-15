# AI_USAGE.md

## Tools used

| Tool | Used for |
|---|---|
| Claude (Anthropic), as a coding agent | Drafting modules, tests and documentation from our implementation plan; running the pipeline and reading its outputs |
| _Each member: list any other AI tools you used (Copilot, ChatGPT, Cursor, …) and for what. Delete this row if none._ | |

How we worked: we split the plan into modules with fixed interfaces and let the agent draft each one. We then ran it end to end, checked its numbers against the evaluation scripts, the database constraints and the tests, and changed the design where the evidence disagreed with the plan. Every member reviewed and owns the modules listed under their name in the README.

## Places where the agent was wrong, and how it was caught

These are real issues from the build. Each one was caught by a check, not by inspection.

1. **The twin conflict rule was far too aggressive.**
   - *Agent's version:* refused a merge whenever two same-DOB records each had a name token the other lacked.
   - *Effect:* optional middle names ("Rani", "Kumar"), initials standing for a surname ("Rekha Devi P" vs "Rekha Devi Pawar") and transliterations ("Veevek" vs "Vivek") all looked like twins. Dev recall fell from 0.99 to 0.90.
   - *Caught by:* breaking down the review queue by reason against dev labels. 97% of "possible twins" cases were the same person.
   - *Fix:* optional middle names, initials and same-sounding tokens now count as matches.
2. **Insurance numbers compared with plain Levenshtein distance.**
   - *Effect:* the typo noise swaps adjacent characters ("019301" → "093101"), which plain Levenshtein counts as 2 edits. 425 true merges on dev were blocked as "insurance numbers disagree".
   - *Caught by:* the same reason breakdown, where 100% of those cases were true matches.
   - *Fix:* switched to OSA distance (a transposition = 1 edit) in both the feature and the conflict rule.
3. **The generator produced impossible people, and the normaliser trusted impossible dates.**
   - *Effect:* children born after the last record date got negative ages in pharmacy records, and the DOB year-typo noise produced birth dates in 2027.
   - *Caught by:* the `CHECK (birth_year BETWEEN 1900 AND 2026)` constraint during the PostgreSQL bulk load, twice.
   - *Fix:* the generator now caps birth dates. The normaliser now treats dates before 1900, in the future, or after the record date as missing.
4. **Candidate pairs built with a pandas self-merge ran out of memory on the 145k-record history partition.**
   - *Effect:* 6.4M pairs, with string columns and an 18-feature matrix held at once.
   - *Caught by:* the process being killed during `scripts.load`.
   - *Fix:* integer-coded numpy pair building, and features computed and scored in 200k-pair chunks. Dev results were identical after the rewrite (same 297,221 pairs).
5. **The review queue was flooded with weak, contradicted pairs.**
   - *Effect:* the first policy queued every conflicting pair above `t_review`. In history, 7,654 "dates of birth disagree" cases were mostly clearly different people.
   - *Caught by:* querying `review_queue` by reason after the first load.
   - *Fix:* a weak pair that also conflicts is now treated as a confirmed non-match. Only strong-but-conflicting pairs and conflict-free band pairs are queued.
6. **Planned to reject the review-queue index without measuring it.**
   - *Effect:* the plan expected `rq_pending` not to be worth it.
   - *Caught by:* `scripts.benchmark`, which showed a 3.9 ms → 0.02 ms improvement on a table that only grows.
   - *Fix:* adopted the index, with the plans committed.

### v2 review (an external review of v1 found these; all fixed, each with a regression test)

7. **Ambiguous API dates silently lost their second reading.** `normalize_dob` decided "numeric?" from the whole list of accepted formats, and the API list contained a month-name format, so `05/08/1990` never got `dob_alt`. The list also lacked the lab's month-first format. Fixed by using the format that actually matched and trying the sending source's own format first (`tests/test_regressions_v2.py`).
8. **Bad input could crash the API with a 500.** A malformed email passed the API but violated the database CHECK, and the dirty PIN `" 600 040 "` was rejected outright. Both are now normalised (invalid values are ignored and the raw value is kept), and any database data-quality rejection maps to 422.
9. **A hard-coded "2026" upper bound on birth dates** (a time bomb) is now computed from today's date, with migration 004 for the database.
10. **Concurrency.** Decide and save ran in separate transactions, so two simultaneous records of one person could create two entities, and a concurrent merge could leave a link pointing at a merged entity. A merge also kept the entity whose id sorted first, so a brand-new `E-A…` API entity could replace an old `E-R…` one. Fixed with advisory locks on blocking keys, row locks ordered before links move, `merged_into` following, and older-entity-wins. There is a concurrency test with two real threads (`tests/test_store_v2.py`).
11. **`/match` scored everything twice and could contradict itself.** Its decision ignored the fuzzy candidates it displayed, and it offered a stored record as its own best match. It now does one candidate search and returns one consistent answer.
12. **The review queue calibration did not transfer.** `t_review` was tuned so review-band cases were 35% true on dev_val (37 cases); on the large sealed sets they are 12–14% true. Reported in docs/evaluation.md rather than re-tuned on the sealed set.

_Each member: add any mistakes you caught yourself while reviewing or changing your modules._

## What we verified ourselves

- Generated data is byte-identical on regeneration (manifest check, plus a determinism test on a small seed).
- The pipeline cannot read ground truth (an import-scan test), and test labels are refused without `allow_test=True`.
- Pairwise F1 matches a hand-computed example.
- Every documented command was run from a fresh copy of the repository against an empty database.
