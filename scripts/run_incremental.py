"""Link the held-back late batches (test, holdout) through the DATABASE path (PgStore),
the same code the /api/v1/batches endpoint runs, and compare with the offline result.

    python -m scripts.run_incremental        -> reports/incremental_db_run.json
"""

from __future__ import annotations

import json
import time

import pandas as pd

from scripts.load import LATE_LINKED_SETS
from scripts.predict import SETS
from src import config
from src.db.connection import connect
from src.db.store import PgStore
from src.evaluation.runs import split_late
from src.models.lgbm import Scorer
from src.normalization.load import load_normalized
from src.resolution.incremental import IncrementalResolver


def main():
    scorer = Scorer.load()
    out = {}
    with connect(autocommit=True) as conn:
        resolver = IncrementalResolver(PgStore(conn), scorer)
        for set_name in LATE_LINKED_SETS:
            _, late = split_late(load_normalized({set_name}))
            t0 = time.time()
            decisions = [resolver.ingest(r) for r in late]
            elapsed = time.time() - t0
            res = {"late_records": len(late), "seconds": round(elapsed, 2),
                   "ms_per_record": round(1000 * elapsed / max(1, len(late)), 2),
                   "actions": pd.Series([d.action for d in decisions]).value_counts().to_dict()}
            offline = config.PREDICTIONS_DIR / f"{SETS[set_name]}_predictions.csv"
            if offline.exists():
                pred = pd.read_csv(offline, dtype=str).set_index("record_id")["entity_id"]
                same = sum(pred.get(d.record_id) == d.entity_id for d in decisions
                           if d.action != "existing")
                fresh = sum(d.action != "existing" for d in decisions)
                res["agreement_with_offline_incremental"] = round(same / max(1, fresh), 4)
            out[set_name] = res
    (config.REPORTS_DIR / "incremental_db_run.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
