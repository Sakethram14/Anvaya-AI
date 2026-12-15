"""PostgreSQL-backed store for the incremental resolver and the API.

All SQL is parameterised. Concurrency model (READ COMMITTED):
  * ingest: atomic() opens ONE transaction and takes transaction-scoped advisory locks on
    the record's blocking keys (sorted, so two ingests can never deadlock). Two records of
    the same person usually share a key, so they are decided one after the other and the
    second sees the first. Decide and save happen inside that same transaction.
  * attach: the target entity row is locked FOR SHARE; if a concurrent review merged it,
    the merged_into chain is followed to the surviving entity, so a link never points at
    a merged entity.
  * review merge: both entity rows are locked FOR UPDATE (in id order) BEFORE links move,
    so it waits for in-flight attaches to that entity and then moves their links too.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import uuid

import psycopg

from src import config
from src.blocking.keys import PASS_CAPS, REFINE_BY, blocking_keys, lock_keys, lookup_keys, refine_value
from src.normalization.normalize import NormRecord, from_db
from src.resolution.incremental import Decision

log = logging.getLogger("anvaya.store")

RECORD_SELECT = """
    SELECT n.*, s.source_system, s.source_record_id, s.record_date
    FROM normalized_records n JOIN source_records s USING (record_id)
"""
FUZZY_LIMIT = 20          # pass B5: trigram neighbours added to the blocking candidates
FUZZY_ONLY_BELOW = 5      # ...only when the key passes found fewer candidates than this
FUZZY_THRESHOLD = 0.5     # pg_trgm similarity threshold for the % operator (default 0.3)
MAX_MERGE_HOPS = 32


def _lock_id(text: str) -> int:
    """Stable signed 64-bit id for pg_advisory_xact_lock."""
    return int.from_bytes(hashlib.blake2b(text.encode(), digest_size=8).digest(), "big", signed=True)


class EntityNotFound(KeyError):
    pass


class PgStore:
    def __init__(self, conn: psycopg.Connection, fuzzy: bool = True):
        self.conn = conn          # autocommit connection; transactions are explicit
        self.fuzzy = fuzzy
        if fuzzy:
            conn.execute("SELECT set_config('pg_trgm.similarity_threshold', %s, false)",
                         (str(FUZZY_THRESHOLD),))

    # ----------------------------------------------------------- transactions
    @contextlib.contextmanager
    def atomic(self, rec: NormRecord):
        with self.conn.transaction():
            keys = lock_keys(rec)
            keys.append(f"src\t{rec.source_system}\t{rec.source_record_id}")
            ids = sorted({_lock_id(k) for k in keys})
            self.conn.execute("SELECT pg_advisory_xact_lock(k) FROM unnest(%s::bigint[]) AS k", (ids,))
            yield

    # ------------------------------------------------------------------ reads
    def has_record(self, source_system: str, source_record_id: str) -> str | None:
        row = self.conn.execute(
            "SELECT record_id FROM source_records WHERE source_system = %s AND source_record_id = %s",
            (source_system, source_record_id)).fetchone()
        return row["record_id"] if row else None

    def candidate_ids(self, rec: NormRecord) -> list[str]:
        """Blocking candidates with per-pass caps applied IN SQL (at most cap+1 ids per key
        cross the wire), oversized blocks refined by their secondary attribute, plus the
        trigram pass when the key passes found few candidates (it is the slowest query,
        and the passes already cover records with a usable phone/DOB/PIN). /match and
        ingestion both call this, so they always see the same candidates."""
        keys = lookup_keys(rec)
        out: set[str] = set()
        if keys:
            how = [REFINE_BY.get(k) for k, _ in keys]
            rows = self.conn.execute(
                """
                SELECT k.key_type, m.n, m.ids, r.n AS refined_n, r.ids AS refined_ids, k.cap
                FROM unnest(%s::text[], %s::text[], %s::int[], %s::text[], %s::text[])
                     AS k(key_type, key_value, cap, refine, refine_value)
                CROSS JOIN LATERAL (
                    SELECT count(*) AS n, array_agg(record_id) AS ids FROM (
                        SELECT b.record_id FROM blocking_keys b
                        WHERE b.key_type = k.key_type AND b.key_value = k.key_value
                        LIMIT k.cap + 1) s) m
                LEFT JOIN LATERAL (
                    SELECT count(*) AS n, array_agg(record_id) AS ids FROM (
                        SELECT b.record_id FROM blocking_keys b
                        JOIN normalized_records nr USING (record_id)
                        WHERE m.n > k.cap AND k.refine_value IS NOT NULL
                          AND b.key_type = k.key_type AND b.key_value = k.key_value
                          AND CASE k.refine WHEN 'pin3' THEN left(nr.pincode, 3)
                                            WHEN 'birth_year' THEN nr.birth_year::text END
                              = k.refine_value
                        LIMIT k.cap + 1) s2) r ON true
                """,
                ([k for k, _ in keys], [v for _, v in keys], [PASS_CAPS[k] for k, _ in keys],
                 how, [refine_value(rec, h) for h in how])).fetchall()
            for r in rows:
                if r["n"] <= r["cap"]:
                    out.update(r["ids"] or [])
                elif r["refined_n"] and r["refined_n"] <= r["cap"]:
                    out.update(r["refined_ids"] or [])
        if self.fuzzy and len(out - {rec.record_id}) < FUZZY_ONLY_BELOW:
            out.update(self.fuzzy_name_ids(rec))
        out.discard(rec.record_id)
        return sorted(out)

    def fuzzy_name_ids(self, rec: NormRecord, limit: int = FUZZY_LIMIT) -> list[str]:
        """Pass B5: trigram similarity on the full name (uses the nr_name_trgm GIN index)."""
        if not rec.full_name_norm:
            return []
        rows = self.conn.execute(
            """SELECT record_id FROM normalized_records
               WHERE full_name_norm %% %s
               ORDER BY similarity(full_name_norm, %s) DESC, record_id
               LIMIT %s""", (rec.full_name_norm, rec.full_name_norm, limit)).fetchall()
        return [r["record_id"] for r in rows if r["record_id"] != rec.record_id]

    def get_records(self, ids: list[str]) -> dict[str, NormRecord]:
        if not ids:
            return {}
        rows = self.conn.execute(RECORD_SELECT + " WHERE n.record_id = ANY(%s)", (list(ids),))
        return {r["record_id"]: from_db(r) for r in rows}

    def entity_of(self, ids: list[str]) -> dict[str, str]:
        rows = self.conn.execute(
            "SELECT record_id, entity_id FROM entity_links WHERE record_id = ANY(%s)", (list(ids),))
        return {r["record_id"]: r["entity_id"] for r in rows}

    def members_batch(self, entity_ids: list[str]) -> dict[str, list[NormRecord]]:
        """Members of several entities in ONE query (no N+1)."""
        out: dict[str, list[NormRecord]] = {e: [] for e in entity_ids}
        if not entity_ids:
            return out
        rows = self.conn.execute(
            """SELECT l.entity_id, n.*, s.source_system, s.source_record_id, s.record_date
               FROM entity_links l
               JOIN normalized_records n USING (record_id)
               JOIN source_records s USING (record_id)
               WHERE l.entity_id = ANY(%s) ORDER BY l.entity_id, l.record_id""",
            (list(entity_ids),))
        for r in rows:
            out[r["entity_id"]].append(from_db(r))
        return out

    def members(self, entity_id: str) -> list[NormRecord]:
        return self.members_batch([entity_id])[entity_id]

    def active_entity(self, entity_id: str) -> str:
        """Follow merged_into to the surviving entity (read-only)."""
        row = self.conn.execute(
            """WITH RECURSIVE chain(entity_id, merged_into, depth) AS (
                   SELECT entity_id, merged_into, 0 FROM patient_entities WHERE entity_id = %s
                   UNION ALL
                   SELECT p.entity_id, p.merged_into, c.depth + 1
                   FROM patient_entities p JOIN chain c ON p.entity_id = c.merged_into
                   WHERE c.depth < %s)
               SELECT entity_id FROM chain WHERE merged_into IS NULL""",
            (entity_id, MAX_MERGE_HOPS)).fetchone()
        if row is None:
            raise EntityNotFound(entity_id)
        return row["entity_id"]

    def _lock_active_for_share(self, entity_id: str) -> str:
        """Lock the target entity FOR SHARE; if it was merged meanwhile, follow merged_into."""
        for _ in range(MAX_MERGE_HOPS):
            row = self.conn.execute(
                "SELECT status, merged_into FROM patient_entities WHERE entity_id = %s FOR SHARE",
                (entity_id,)).fetchone()
            if row is None:
                raise EntityNotFound(entity_id)
            if row["status"] == "active":
                return entity_id
            entity_id = row["merged_into"]
        raise RuntimeError("merged_into chain too long")

    # ----------------------------------------------------------------- writes
    def save(self, rec: NormRecord, decision: Decision, model_version: str) -> Decision:
        with self.conn.transaction():
            self.conn.execute(
                """INSERT INTO source_records (record_id, source_system, source_record_id,
                                              raw_payload, record_date)
                   VALUES (%s, %s, %s, %s, %s)""",
                (rec.record_id, rec.source_system, rec.source_record_id,
                 json.dumps(rec.raw or {}, default=str), rec.record_date))
            row = rec.to_db_row()
            row["normalization_version"] = config.NORMALIZATION_VERSION
            cols = list(row)
            self.conn.execute(
                f"INSERT INTO normalized_records ({', '.join(cols)}) "
                f"VALUES ({', '.join(['%s'] * len(cols))})", [row[c] for c in cols])
            with self.conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO blocking_keys (key_type, key_value, record_id) VALUES (%s, %s, %s)",
                    [(k, v, rec.record_id) for k, v in blocking_keys(rec)])
            if decision.action == "new_entity":
                self.conn.execute("INSERT INTO patient_entities (entity_id) VALUES (%s)",
                                  (decision.entity_id,))
                self._audit(decision.entity_id, rec.record_id, "create", {"reason": decision.reason})
                decided_by, score = "singleton", None
            else:
                target = self._lock_active_for_share(decision.entity_id)
                if target != decision.entity_id:
                    decision.reason += f" (entity {decision.entity_id} was merged into {target})"
                    decision.entity_id = target
                self._audit(target, rec.record_id, "attach",
                            {"score": decision.score, "reason": decision.reason})
                decided_by, score = "model", decision.score
            self.conn.execute(
                """INSERT INTO entity_links (record_id, entity_id, match_score, decided_by, model_version)
                   VALUES (%s, %s, %s, %s, %s)""",
                (rec.record_id, decision.entity_id, score, decided_by, model_version))
            for item in decision.reviews:
                a, b = sorted((item.record_a, item.record_b))
                self.conn.execute(
                    """INSERT INTO review_queue (record_a, record_b, score, reason)
                       VALUES (%s, %s, %s, %s) ON CONFLICT (record_a, record_b) DO NOTHING""",
                    (a, b, min(1.0, max(0.0, item.score)), item.reason))
        return decision

    def _audit(self, entity_id, record_id, action, details):
        self.conn.execute(
            "INSERT INTO audit_events (entity_id, record_id, action, details) VALUES (%s, %s, %s, %s)",
            (entity_id, record_id, action, json.dumps(details, default=str)))

    # ------------------------------------------------------- record / entity
    def get_record_detail(self, record_id: str) -> dict | None:
        row = self.conn.execute(
            """SELECT s.record_id, s.source_system, s.source_record_id, s.record_date, s.ingested_at,
                      s.raw_payload, n.full_name_norm, n.name_tokens, n.dob, n.dob_alt,
                      n.dob_is_placeholder, n.birth_year, n.gender, n.phone, n.pincode,
                      n.address_norm, n.insurance_partial, n.email, n.normalization_version,
                      l.entity_id, l.match_score, l.decided_by, l.model_version, l.assigned_at
               FROM source_records s
               JOIN normalized_records n USING (record_id)
               LEFT JOIN entity_links l USING (record_id)
               WHERE s.record_id = %s""", (record_id,)).fetchone()
        if row is not None and isinstance(row["raw_payload"], str):
            # databases bulk-loaded before v2.1 hold the payload double-encoded as a JSON string;
            # source_records is immutable, so unwrap on read instead of rewriting history
            row["raw_payload"] = json.loads(row["raw_payload"])
        return row

    def detach_record(self, record_id: str, reason: str) -> dict:
        """Split one record out of its entity into a new singleton entity (manual unmerge)."""
        with self.conn.transaction():
            for _ in range(MAX_MERGE_HOPS):
                link = self.conn.execute("SELECT entity_id FROM entity_links WHERE record_id = %s",
                                         (record_id,)).fetchone()
                if link is None:
                    raise KeyError(record_id)
                old = link["entity_id"]
                self.conn.execute("SELECT 1 FROM patient_entities WHERE entity_id = %s FOR UPDATE", (old,))
                # a concurrent merge may have moved the record while we waited for the lock:
                # re-read, and retry on the surviving entity (as resolve_review does)
                again = self.conn.execute("SELECT entity_id FROM entity_links WHERE record_id = %s",
                                          (record_id,)).fetchone()
                if again is not None and again["entity_id"] == old:
                    break
            else:
                raise RuntimeError(f"could not lock the entity of {record_id}")
            size = self.conn.execute("SELECT count(*) AS n FROM entity_links WHERE entity_id = %s",
                                     (old,)).fetchone()["n"]
            if size <= 1:
                raise ValueError(f"record {record_id} is already alone in {old}")
            new = f"E-{record_id}"
            if self.conn.execute("SELECT 1 FROM patient_entities WHERE entity_id = %s", (new,)).fetchone():
                new = f"E-{record_id}-{uuid.uuid4().hex[:6]}"
            self.conn.execute("INSERT INTO patient_entities (entity_id) VALUES (%s)", (new,))
            self.conn.execute(
                """UPDATE entity_links SET entity_id = %s, decided_by = 'review', match_score = NULL,
                          assigned_at = now() WHERE record_id = %s""", (new, record_id))
            self._audit(new, record_id, "detach", {"from": old, "reason": reason})
        log.info(json.dumps({"event": "record_detached", "record_id": record_id, "from": old, "to": new}))
        return {"record_id": record_id, "from_entity": old, "to_entity": new}

    # ---------------------------------------------------------------- reviews
    REVIEW_SORTS = {"oldest": "q.created_at, q.review_id", "score_desc": "q.score DESC, q.review_id",
                    "score_asc": "q.score, q.review_id"}

    def list_reviews(self, limit: int = 50, status: str = "pending", reason: str | None = None,
                     min_score: float | None = None, max_score: float | None = None,
                     sort: str = "oldest") -> list[dict]:
        side = """json_build_object('record_id', s.record_id, 'source_system', s.source_system,
                     'full_name', n.full_name_norm, 'dob', n.dob, 'birth_year', n.birth_year,
                     'gender', n.gender, 'phone', n.phone, 'pincode', n.pincode,
                     'insurance_partial', n.insurance_partial, 'email', n.email,
                     'entity_id', l.entity_id)"""
        order = self.REVIEW_SORTS[sort]
        return self.conn.execute(
            f"""SELECT q.review_id, q.record_a, q.record_b, q.score, q.reason, q.status, q.created_at,
                       a.summary AS record_a_summary, b.summary AS record_b_summary
                FROM review_queue q
                CROSS JOIN LATERAL (SELECT {side} AS summary FROM source_records s
                    JOIN normalized_records n USING (record_id)
                    LEFT JOIN entity_links l USING (record_id) WHERE s.record_id = q.record_a) a
                CROSS JOIN LATERAL (SELECT {side} AS summary FROM source_records s
                    JOIN normalized_records n USING (record_id)
                    LEFT JOIN entity_links l USING (record_id) WHERE s.record_id = q.record_b) b
                WHERE q.status = %s
                  AND (%s::text IS NULL OR q.reason = %s)
                  AND (%s::real IS NULL OR q.score >= %s)
                  AND (%s::real IS NULL OR q.score <= %s)
                ORDER BY {order} LIMIT %s""",
            (status, reason, reason, min_score, min_score, max_score, max_score, limit)).fetchall()

    def review_reasons(self) -> list[dict]:
        return self.conn.execute(
            """SELECT reason, count(*) AS pending FROM review_queue WHERE status = 'pending'
               GROUP BY reason ORDER BY pending DESC""").fetchall()

    def resolve_review(self, review_id: int, accept: bool) -> dict:
        """Accept: merge the two records' entities; the OLDER entity (created_at, then id)
        survives. Reject: close the case. Both entity rows are locked before links move."""
        with self.conn.transaction():
            item = self.conn.execute(
                "SELECT * FROM review_queue WHERE review_id = %s FOR UPDATE", (review_id,)).fetchone()
            if item is None:
                raise KeyError(review_id)
            if item["status"] != "pending":
                raise ValueError(f"review {review_id} is already {item['status']}")
            result = {"entity_id": None, "merged": None}
            if accept:
                for _ in range(MAX_MERGE_HOPS):
                    ents = self.entity_of([item["record_a"], item["record_b"]])
                    ea, eb = ents[item["record_a"]], ents[item["record_b"]]
                    locked = self.conn.execute(
                        """SELECT entity_id, status, created_at FROM patient_entities
                           WHERE entity_id = ANY(%s) ORDER BY entity_id FOR UPDATE""",
                        (sorted({ea, eb}),)).fetchall()
                    # links may have moved while we waited for the locks: re-check
                    again = self.entity_of([item["record_a"], item["record_b"]])
                    if again == ents and all(r["status"] == "active" for r in locked):
                        break
                else:
                    raise RuntimeError("could not lock a stable pair of entities")
                if ea != eb:
                    keep, gone = (r["entity_id"] for r in
                                  sorted(locked, key=lambda r: (r["created_at"], r["entity_id"])))
                    self.conn.execute(
                        """UPDATE entity_links SET entity_id = %s, decided_by = 'review', assigned_at = now()
                           WHERE entity_id = %s""", (keep, gone))
                    self.conn.execute(
                        """UPDATE patient_entities SET status = 'merged', merged_into = %s
                           WHERE entity_id = %s""", (keep, gone))
                    self._audit(keep, None, "merge", {"merged": gone, "review_id": review_id})
                    result = {"entity_id": keep, "merged": gone}
                else:
                    result = {"entity_id": ea, "merged": None}
            status = "accepted" if accept else "rejected"
            self.conn.execute(
                "UPDATE review_queue SET status = %s, resolved_at = now() WHERE review_id = %s",
                (status, review_id))
            self._audit(result["entity_id"], None, "review_accept" if accept else "review_reject",
                        {"review_id": review_id})
        log.info(json.dumps({"event": "review_resolved", "review_id": review_id, "status": status,
                             **result}))
        return {"review_id": review_id, "status": status, **result}
