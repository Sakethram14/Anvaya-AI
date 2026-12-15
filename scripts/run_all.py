"""Everything the database-backed app needs, in order (used by `docker compose up`).

    python -m scripts.run_all            # migrate, generate+verify data, load, link late batch, benchmark
    python -m scripts.run_all --serve    # ... then start the API on :8000

Idempotent: steps whose output already exists are skipped. Takes about 6 minutes on a
2-core laptop the first time (most of it is scoring 6.4M candidate pairs in the history set).
It does NOT retrain the model or re-score the sealed test: those artefacts are committed
(models/, predictions/) and reproducible with scripts.train / scripts.predict.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time

from scripts import benchmark, generate_data, load, run_incremental
from src.db.connection import connect
from src.db.migrate import migrate


def step(name, fn, *args):
    t = time.time()
    print(f"==> {name}", flush=True)
    result = fn(*args)
    print(f"    done in {time.time() - t:.1f}s", flush=True)
    return result


def late_batch_pending() -> bool:
    """True while some generated record (R...) is not yet in the database."""
    with connect() as conn:
        n = conn.execute("SELECT count(*) AS n FROM source_records WHERE record_id LIKE 'R%'"
                         ).fetchone()["n"]
    from src.normalization.load import load_partitions
    return n < len(load_partitions())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--skip-benchmark", action="store_true")
    args = ap.parse_args(argv)
    step("migrations", migrate)
    if step("data (generate or verify against MANIFEST.sha256)", generate_data.main, []) != 0:
        sys.exit("data does not match the manifest -- check pinned numpy/pandas versions")
    step("bulk load + batch entity assignment", load.main, [])
    if late_batch_pending():
        step("late batch through the incremental database path", run_incremental.main)
    if not args.skip_benchmark:
        step("index benchmark (EXPLAIN before/after)", benchmark.main)
    if args.serve:
        subprocess.run([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0",
                        "--port", "8000"], check=True)


if __name__ == "__main__":
    main()
