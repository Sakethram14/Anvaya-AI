"""Query-plan evidence for every index in database/migrations/002_indexes.sql.
A case marked "adopt": False is measured and then dropped again (kept for future
candidates that do not earn their place).

For each query the system runs: drop the index, ANALYZE, EXPLAIN (ANALYZE, BUFFERS)
with a common and a rare parameter; create the index, VACUUM ANALYZE, EXPLAIN again.
Plans go to reports/query_plans/, the summary to reports/query_plans/summary.json and .md.

    python -m scripts.benchmark
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from src import config
from src.blocking.keys import PASS_CAPS
from src.db.connection import connect

OUT = config.REPORTS_DIR / "query_plans"
REPEATS = 3  # run each EXPLAIN this many times and keep the last (warm cache)


def pick_params(conn) -> dict:
    """Representative parameters chosen from the data, not hand-picked."""
    common_key = conn.execute(
        """SELECT key_type, key_value, count(*) n FROM blocking_keys WHERE key_type = 'phon_year'
           GROUP BY 1, 2 HAVING count(*) <= %s ORDER BY n DESC, key_value LIMIT 1""",
        (PASS_CAPS["phon_year"],)).fetchone()
    rare_key = conn.execute(
        """SELECT key_type, key_value FROM blocking_keys WHERE key_type = 'phone'
           GROUP BY 1, 2 HAVING count(*) = 2 ORDER BY key_value LIMIT 1""").fetchone()
    common_name = conn.execute(
        """SELECT full_name_norm FROM normalized_records WHERE full_name_norm IS NOT NULL
           GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 1""").fetchone()["full_name_norm"]
    rare_name = conn.execute(
        """SELECT full_name_norm FROM normalized_records WHERE full_name_norm IS NOT NULL
           GROUP BY 1 HAVING count(*) = 1 ORDER BY 1 LIMIT 1""").fetchone()["full_name_norm"]
    big_entity = conn.execute(
        """SELECT entity_id FROM entity_links GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 1"""
    ).fetchone()["entity_id"]
    small_entity = conn.execute(
        """SELECT entity_id FROM entity_links GROUP BY 1 HAVING count(*) = 1 ORDER BY 1 LIMIT 1"""
    ).fetchone()["entity_id"]
    return {"common_key": common_key, "rare_key": rare_key, "common_name": common_name,
            "rare_name": rare_name, "big_entity": big_entity, "small_entity": small_entity}


def cases(p: dict) -> list[dict]:
    bk_sql = ("SELECT record_id FROM blocking_keys WHERE key_type = %s AND key_value = ANY(%s)")
    trgm_sql = ("SELECT record_id, similarity(full_name_norm, %s) AS s FROM normalized_records "
                "WHERE full_name_norm %% %s ORDER BY s DESC, record_id LIMIT 50")
    el_sql = "SELECT record_id FROM entity_links WHERE entity_id = %s"
    return [
        {"index": "bk_lookup", "table": "blocking_keys", "query": bk_sql,
         "create": "CREATE UNIQUE INDEX bk_lookup ON blocking_keys (key_type, key_value, record_id)",
         "params": {"common": (p["common_key"]["key_type"], [p["common_key"]["key_value"]]),
                    "rare": (p["rare_key"]["key_type"], [p["rare_key"]["key_value"]])}},
        {"index": "nr_name_trgm", "table": "normalized_records", "query": trgm_sql,
         "create": "CREATE INDEX nr_name_trgm ON normalized_records USING GIN "
                   "(full_name_norm gin_trgm_ops)",
         "params": {"common": (p["common_name"], p["common_name"]),
                    "rare": (p["rare_name"], p["rare_name"])}},
        {"index": "el_entity", "table": "entity_links", "query": el_sql,
         "create": "CREATE INDEX el_entity ON entity_links (entity_id)",
         "params": {"common": (p["big_entity"],), "rare": (p["small_entity"],)}},
        {"index": "rq_pending", "table": "review_queue",
         "query": "SELECT review_id, record_a, record_b, score, reason FROM review_queue "
                  "WHERE status = 'pending' ORDER BY created_at, review_id LIMIT %s",
         "create": "CREATE INDEX rq_pending ON review_queue (created_at, review_id) "
                   "WHERE status = 'pending'",
         "params": {"first_page": (50,)}},
    ]


def explain(conn, sql, params) -> str:
    text = ""
    for _ in range(REPEATS):
        rows = conn.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql, params).fetchall()
        text = "\n".join(r["QUERY PLAN"] for r in rows)
    return text


def summarize(plan: str) -> dict:
    exec_ms = float(re.search(r"Execution Time: ([\d.]+) ms", plan).group(1))
    nodes = re.findall(r"(Seq Scan|Parallel Seq Scan|Index Only Scan|Index Scan|"
                       r"Bitmap Index Scan|Bitmap Heap Scan)", plan)
    first_buffers = next((ln for ln in plan.splitlines() if "Buffers:" in ln), "")
    hits = sum(int(x) for x in re.findall(r"hit=(\d+)", first_buffers))
    reads = sum(int(x) for x in re.findall(r"read=(\d+)", first_buffers))
    return {"execution_ms": exec_ms, "scan_nodes": sorted(set(nodes)), "top_node_buffers": hits + reads}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    summary = []
    with connect(autocommit=True) as conn:
        params = pick_params(conn)
        for case in cases(params):
            conn.execute(f"DROP INDEX IF EXISTS {case['index']}")
            conn.execute(f"VACUUM ANALYZE {case['table']}")
            before = {k: explain(conn, case["query"], v) for k, v in case["params"].items()}
            conn.execute(case["create"])
            conn.execute(f"VACUUM ANALYZE {case['table']}")
            after = {k: explain(conn, case["query"], v) for k, v in case["params"].items()}
            if not case.get("adopt", True):
                conn.execute(f"DROP INDEX IF EXISTS {case['index']}")
            for label in case["params"]:
                Path(OUT / f"{case['index']}_{label}_before.txt").write_text(
                    f"-- {case['query']}\n-- params: {case['params'][label]}\n\n{before[label]}\n")
                Path(OUT / f"{case['index']}_{label}_after.txt").write_text(
                    f"-- {case['query']}\n-- params: {case['params'][label]}\n\n{after[label]}\n")
                b, a = summarize(before[label]), summarize(after[label])
                summary.append({"index": case["index"], "param": label,
                                "adopted": case.get("adopt", True),
                                "before_ms": b["execution_ms"], "after_ms": a["execution_ms"],
                                "before_nodes": b["scan_nodes"], "after_nodes": a["scan_nodes"],
                                "before_buffers": b["top_node_buffers"],
                                "after_buffers": a["top_node_buffers"]})
        rows = conn.execute("""SELECT relname, n_live_tup FROM pg_stat_user_tables
                               WHERE relname IN ('blocking_keys','normalized_records','entity_links')
                               ORDER BY relname""").fetchall()
    (OUT / "summary.json").write_text(json.dumps({"tables": rows, "results": summary}, indent=2,
                                                 default=str) + "\n")
    lines = ["| Index | Adopted | Parameter | Before: plan | Before ms | After: plan | After ms | "
             "Buffers before → after |", "|---|---|---|---|---:|---|---:|---|"]
    for s in summary:
        adopted = "yes" if s["adopted"] else "no"
        lines.append(f"| `{s['index']}` | {adopted} | {s['param']} | {', '.join(s['before_nodes'])} | "
                     f"{s['before_ms']:.2f} | {', '.join(s['after_nodes'])} | {s['after_ms']:.3f} | "
                     f"{s['before_buffers']} → {s['after_buffers']} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print("table rows:", {r["relname"]: r["n_live_tup"] for r in rows})


if __name__ == "__main__":
    main()
