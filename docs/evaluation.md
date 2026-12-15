# Evaluation and error analysis

**Metrics** (`src/evaluation/metrics.py`):
- **Pairwise F1**, the track metric. It counts pairs of records placed in the same entity and is computed exactly from the true × predicted contingency table.
- **B-cubed F1** and **entity accuracy** (the share of true people reproduced exactly) are reported alongside it. Pairwise scores weight big clusters quadratically, which can hide mistakes on singletons and small clusters.

All three metrics are unit-tested against hand-worked examples.

**Protocol.**
- The model trains on **dev_train** (15,752 records).
- Thresholds and every design choice are tuned on **dev_val** (5,253 records).
- Name-frequency statistics come from the reference partitions (history, dev). They are label-free, and no sealed set is ever counted.
- Sealed sets are scored once by `scripts.predict` and `scripts.evaluate`.

## Two sealed sets, and why

| Set | Records / people | Role |
|---|---|---|
| **test** (v1's sealed test) | 42,843 / 16,471 | v1 was scored on it once. v1's **error analysis on this set shaped v2's changes** (the initial pass, name frequency, review hygiene), so it is no longer a clean test for v2 |
| **holdout_v2** | 41,000 / 15,718 | Whole households carved out of the history partition, which had **never been evaluated against truth**. It was **sealed before any v2 modelling** by a salted hash of the household id (`data/splits/holdout_v2.csv`, in the manifest). This is **v2's headline number** |

## Headline results

| System | Set | Precision | Recall | **Pairwise F1** | B-cubed F1 | Entity acc. |
|---|---|---:|---:|---:|---:|---:|
| Rule baseline + connected components | holdout | 0.9693 | 0.8599 | 0.9113 | 0.9422 | 0.804 |
| **Anvaya v2 (batch + incremental late batch)** | **holdout** | **0.9882** | **0.9894** | **0.9888** | **0.9927** | **0.969** |
| v2, full batch rerun | holdout | 0.9890 | 0.9904 | 0.9897 | 0.9935 | 0.972 |
| v2 + oracle reviewer (upper bound) | holdout | 0.9853 | 0.9958 | 0.9905 | 0.9947 | 0.976 |
| Anvaya v1 | test | 0.9919 | 0.9875 | 0.9897 | 0.9928 | 0.969 |
| Anvaya v2 | test (seen by v1's analysis) | 0.9903 | 0.9894 | 0.9899 | 0.9931 | 0.969 |

**What changed from v1 to v2.** On the same test set, overall F1 is unchanged (0.9897 → 0.9899), but the errors moved:
- **Recall improved:** missed pairs fell from 794 to 674, from the new initial+surname blocking pass and adaptive block caps.
- **Precision fell slightly:** false pairs rose from 512 to 616, because dev tuning chose a lower merge threshold (0.65 vs 0.75; dev F1 is flat between 0.60 and 0.65).
- **Name-frequency features did not cut false merges** as hoped. They rank mid-table in importance.
- **The review queue shrank by a third** (1,884 → 1,247 cases on test).

v2's main gains are correctness and robustness (the P0–P1 fixes below), not raw accuracy. The holdout result (0.9888) is in line with test, which suggests the v1 test numbers were not overfit.

## Level 1: blocking and rule baseline (dev_val)

| | v1 | v2 |
|---|---:|---:|
| Blocking passes | 6, global cap 100 | 8, per-pass caps, oversized blocks refined |
| Candidate pairs | 28,616 | 38,633 (99.72% of all pairs skipped) |
| **Blocking recall** | 98.8% | **99.4%** |
| Rule baseline, pair level (P / R) | 0.997 / 0.730 | 0.997 / 0.726 |
| Rule baseline + connected components, F1 | 0.9157 | 0.9157 |

## Level 2: learned matcher and grouping (dev_val ablation, v2)

| System | Precision | Recall | F1 | B-cubed F1 | Entity acc. |
|---|---:|---:|---:|---:|---:|
| Rule baseline + connected components | 0.9881 | 0.8531 | 0.9157 | 0.9440 | 0.814 |
| Logistic regression + conflict-aware (t=0.5) | 0.9934 | 0.9873 | 0.9903 | 0.9918 | 0.963 |
| LightGBM + naive connected components | 0.9752 | 0.9948 | 0.9849 | 0.9920 | 0.966 |
| **LightGBM + conflict-aware grouping (final)** | **0.9964** | **0.9942** | **0.9953** | **0.9956** | **0.980** |
| Final + oracle reviewer | 0.9950 | 0.9968 | 0.9959 | 0.9969 | 0.985 |

- **Twins** (294 labelled pairs): kept apart **95.9%** with conflict-aware grouping vs 79.6% with naive components.
- **Thresholds:**
  - `t_merge = 0.65`: best dev_val F1 with precision ≥ 0.99.
  - `t_review = 0.05`: best oracle F1 with the queue ≤ 1% of records and review-band cases ≥ 30% true on dev_val.
- **Feature importance (gain):** phone_exact, dob_diff_days, year_diff, dob_exact, phon_overlap, addr_sim, initials_compat …
  - name_commonness and shared_token_idf are 14th and 16th.
  - `email_exact` has zero gain. Only the fifth source carries an email, and a person rarely has two such records, so email pairs barely occur. The email blocking pass and feature are in place for sources that do share emails.

## Review queue (v2 changes and an honest miss)

v2 changes:
- at most one review-band case per record or cluster;
- no band cases once a record has attached;
- weak "known genders differ" conflicts (score below 0.90) are dropped;
- one case per pair of clusters.

| | v1 (test) | v2 (test) | v2 (holdout) |
|---|---:|---:|---:|
| Cases | 1,884 (4.4% of records) | **1,247 (2.9%)** | 1,155 (2.8%) |
| True-match share | 21.4% | 16.4% | 15.8% |
| "score in review band": size / precision | 1,290 / 16% | 710 / 13.5% | 625 / 12.5% |
| "possible twins" | 62% | 44% | 52% |
| "another strong entity" | 68% | 48% | 31% |

**The miss:** `t_review` was calibrated so that band cases were 35% true on dev_val. On the large sets they are 12–14% true. dev_val produced only 37 band cases, too few to calibrate on. The queue is a third smaller, but not more precise.

The next step is to calibrate on a larger dev split, or to rank the queue by a calibrated probability rather than a fixed band. A reviewer should still triage by reason: "possible twins" and "another strong entity" are worth looking at first, while "dates of birth disagree" (9–11% true) can wait.

## Error analysis (holdout, `reports/holdout_v2_results.json`)

**Missed links (649 pairs) by cause:**

| Cause | Pairs |
|---|---:|
| not a blocking candidate | 222 |
| scored below the merge threshold | 151 |
| blocked by a conflicting cluster member | 103 |
| sent to review (band 76, twins 34, DOB 26, duplicate entity 24, other 15) | 175 |

- Pharmacy is involved in most misses (hospital/pharmacy 125, lab/pharmacy 106, clinic/pharmacy 92): age instead of DOB, PIN and gender often missing.
- "Blocked by a conflicting cluster member" rose from 13 (v1, test) to 103. A lower merge threshold makes more early merges, and an early wrong merge then blocks a later correct one.

**False merges (725 pairs):**
- **Typical case:** a common name with one side missing DOB and phone. The fields involved are name_differs 616 and dob_missing 448, and the noise tags are dob_missing, pin_missing and initials.
- Spread evenly across source pairs.

### What we would try next
1. Calibrate `t_review`, or a probability-ranked queue, on a larger dev split (see the miss above).
2. Choose `t_merge` against B-cubed or entity accuracy too, not just pairwise F1 on 5k records. The pairwise F1 plateau hides the precision/recall trade.
3. Feed common-name frequency into the conflict rules, for example requiring DOB or phone agreement before merging two very common names, instead of only as a model feature.
4. Active learning from reviewer decisions.

## Incremental vs full batch

| Set | Late records | Incremental F1 | Full rerun F1 | Incremental cost |
|---|---:|---:|---:|---|
| holdout | 4,100 | 0.9888 | 0.9897 | 6.8 ms/record offline |
| test | 4,284 | 0.9899 | 0.9906 | 6.9 ms/record offline |

Through PostgreSQL the same late batches are linked by the API code path (`reports/incremental_db_run.json`). That costs 23 ms per record on test and 26 ms on holdout, including the locks and the gated trigram pass. Its decisions agree with the offline incremental run on **99.1%** (test) and **98.5%** (holdout) of late records. The database path differs on purpose: it sees all partitions at once (so blocks are bigger and get refined), and it adds trigram candidates when the key passes find few.

## Reproduce

```bash
python -m scripts.train                     # dev only -> models/, reports/level1_dev.json, sweeps
python -m scripts.ablations                 # dev only -> reports/ablations_dev_val.json
python -m scripts.predict --set holdout     # sealed, once -> predictions/holdout_v2_*.csv
python -m scripts.predict --set test
python -m scripts.evaluate --set holdout --error-analysis
python -m scripts.evaluate --set test
python -m scripts.evaluate --set test --predictions predictions/v1/sealed_test_predictions.csv   # v1
```
