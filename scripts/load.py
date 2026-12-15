"""Load all generated records into PostgreSQL and assign entities with the committed model.

    python -m scripts.load            # skips if the database already holds records
    python -m scripts.load --reset    # truncate and reload

Bulk loads use COPY. Entities come from the batch pipeline run per partition
(partitions are identity-disjoint). The late batches of the sealed sets (test, holdout)
are NOT bulk-loaded: they are linked afterwards through the incremental database path
(python -m scripts.run_incremental).
"""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict

from src import config
from src.blocking.keys import blocking_keys
from src.db.connection import connect
from src.db.migrate import migrate
from src.models.lgbm import Scorer
from src.normalization.load import load_normalized, load_partitions
from src.pipeline import run_batch

NORM_COLS = ["record_id", "full_name_norm", "name_tokens", "dob", "dob_alt", "dob_is_placeholder",
             "birth_year", "gender", "phone", "pincode", "address_norm", "insurance_partial",
             "email", "normalization_version"]
NORM_TYPES = ["text", "text", "text[]", "date", "date", "bool", "int2", "text", "text",
              "text", "text", "text", "text", "text"]


LATE_LINKED_SETS = ("test", "holdout")


def held_back_ids() -> set[str]:
    """Late batches of the sealed sets: linked later through the incremental DB path."""
    parts = load_partitions()
    return set(parts.loc[parts["partition"].isin(LATE_LINKED_SETS) & (parts["is_late"] == 1),
                         "record_id"])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    args = ap.parse_args(argv)
    t0 = time.time()
    migrate()
    with connect(autocommit=True) as conn:
        n = conn.execute("SELECT count(*) AS n FROM source_records").fetchone()["n"]
        if n and not args.reset:
            print(f"database already holds {n} records -- skipping load (use --reset to reload)")
            return
        if args.reset:
            conn.execute("""TRUNCATE audit_events, review_queue, entity_links, patient_entities,
                            blocking_keys, normalized_records, source_records RESTART IDENTITY""")

    scorer = Scorer.load()
    parts = load_partitions().set_index("record_id")["partition"]
    held = held_back_ids()
    records = {r: x for r, x in load_normalized().items() if r not in held}
    print(f"normalised {len(records)} records ({len(held)} late-batch records held back) "
          f"in {time.time() - t0:.1f}s")

    entity_of, link_score, reviews = {}, {}, []
    by_part = defaultdict(dict)
    for rid, rec in records.items():
        by_part[parts[rid]][rid] = rec
    for part, recs in sorted(by_part.items()):
        t = time.time()
        res = run_batch(recs, scorer)
        entity_of.update(res.entity_of)
        reviews.extend(res.reviews)
        same = res.pairs[res.pairs["a"].map(res.entity_of) == res.pairs["b"].map(res.entity_of)]
        best = same.melt(id_vars="score", value_vars=["a", "b"])[["value", "score"]]
        link_score.update(best.groupby("value")["score"].max().to_dict())
        print(f"  batch {part}: {len(recs)} records, {len(set(res.entity_of.values()))} entities, "
              f"{len(res.reviews)} reviews ({time.time() - t:.1f}s)")

    t = time.time()
    with connect() as conn:
        with conn.cursor() as cur:
            with cur.copy("COPY source_records (record_id, source_system, source_record_id, "
                          "raw_payload, record_date) FROM STDIN") as cp:
                cp.set_types(["text", "text", "text", "jsonb", "date"])
                for rid, r in records.items():
                    # pass the dict: the jsonb dumper encodes it once. Passing json.dumps(...)
                    # here double-encoded every payload into a JSON *string* (fixed in v2.1).
                    cp.write_row((rid, r.source_system, r.source_record_id,
                                  r.raw or {}, r.record_date))
            with cur.copy(f"COPY normalized_records ({', '.join(NORM_COLS)}) FROM STDIN") as cp:
                cp.set_types(NORM_TYPES)
                for r in records.values():
                    row = r.to_db_row()
                    row["normalization_version"] = config.NORMALIZATION_VERSION
                    cp.write_row([row[c] for c in NORM_COLS])
            with cur.copy("COPY blocking_keys (key_type, key_value, record_id) FROM STDIN") as cp:
                for rid, r in records.items():
                    for k, v in blocking_keys(r):
                        cp.write_row((k, v, rid))
            with cur.copy("COPY patient_entities (entity_id) FROM STDIN") as cp:
                for eid in sorted(set(entity_of.values())):
                    cp.write_row((eid,))
            with cur.copy("COPY entity_links (record_id, entity_id, match_score, decided_by, "
                          "model_version) FROM STDIN") as cp:
                for rid, eid in entity_of.items():
                    s = link_score.get(rid)
                    cp.write_row((rid, eid, None if s is None else float(s),
                                  "singleton" if s is None else "model", scorer.version))
            with cur.copy("COPY review_queue (record_a, record_b, score, reason) FROM STDIN") as cp:
                seen = set()
                for item in reviews:
                    a, b = sorted((item.record_a, item.record_b))
                    if (a, b) not in seen:
                        seen.add((a, b))
                        cp.write_row((a, b, float(item.score), item.reason))
            cur.execute("INSERT INTO audit_events (action, details) VALUES ('bulk_load', %s)",
                        (json.dumps({"records": len(records), "entities": len(set(entity_of.values())),
                                     "reviews": len(seen), "model_version": scorer.version}),))
        conn.commit()
    with connect(autocommit=True) as conn:
        conn.execute("VACUUM ANALYZE")
    print(f"loaded into PostgreSQL in {time.time() - t:.1f}s; total {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
