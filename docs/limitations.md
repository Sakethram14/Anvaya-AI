# Known limitations

**Data**
- **The data is synthetic.** Names, noise rates and household structures are our assumptions (DATA.md). Real records have correlated, source-specific errors and far more name variety, so expect lower accuracy on real data until thresholds are recalibrated.
- **Placeholder fifth source.** The `tpa` format, its extra field (`member_email`) and migration 003 stand in for the kickoff announcement and must be replaced when it is published.
- **Email carries almost no signal here.** Only the fifth source has it, and people rarely have two such records. The blocking pass and feature exist for real sources that share emails.

**Matching**
- **Blocking still misses about 0.6% of true pairs** (99.4% recall on dev; 222 pairs on the holdout). These are mostly records with no DOB, no phone and a heavily abbreviated or misspelled name.
- **Common names with missing DOB still cause most false merges.** The name-frequency features did not reduce them. A rule-level guard (stricter evidence for very common names) is the next thing to try.
- **The review threshold did not transfer.** It was calibrated on dev_val, where only 37 review-band cases occurred, and band cases are 12–14% true on the large sets instead of the 35% targeted. Calibrate on a larger dev split, or rank the queue by probability.
- **Lower merge threshold, more cascades.** v2's `t_merge = 0.65` (tuned on dev) raised recall but let more early wrong merges block later correct ones (103 holdout pairs vs 13 in v1).
- **Twins are kept apart about 96%, not 100%.** The rule needs both records to carry the given name.
- **Incremental decisions are final.** A late record cannot pull two existing entities together. It flags "possible duplicate entities" for review instead, which costs about 0.001 F1 vs a full rerun.

**System**
- **Batch and incremental treat an oversized initial-surname block differently.** When more than 30 full-name records share an initial-surname key, the batch pipeline drops that cross-role block, while the incremental path splits it by PIN region (as it does for other passes). The batch side also does not cap the initial side. Aligning them changes the training pairs, so it needs a retrain and new sealed-set predictions; it is left for after the hackathon. The batch–incremental agreement figures in `reports/` already include this difference.
- **Advisory locks serialise records that share a blocking key** (for the asymmetric initial-surname pass, the key without its role, so "Rahul B" and "Rahul Banerjee" share a lock). Two records of one person that share no key at all, and meet only through the trigram pass, are not serialised. That is rare, and a reviewer can merge them.
- **The rate limit is per process.** Behind several workers or replicas, use a gateway for a global limit. With `API_KEY` unset (the default), the API is open: fine on localhost, not beyond.
- **Real patient data would need more:** encryption at rest, access logging and DPDP-compliant handling.
- **Partitioning is designed, not implemented** (docs/data_model.md). At about 200k records it showed no need.
- **Throughput is single-node.** The initial batch over about 104k history records takes several minutes on 2 cores, and ingestion costs about 23–26 ms per record through PostgreSQL.
- **No live deployment.** The repository runs locally through Docker Compose.
