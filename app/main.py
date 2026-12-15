"""Anvaya AI REST API.

    uvicorn app.main:app --host 0.0.0.0 --port 8000      # docs at /docs

Security (optional, off by default for local use):
  API_KEY=...                 -> /api/v1/* requires header  X-API-Key: <key>
  RATE_LIMIT_PER_MINUTE=120   -> per-client request limit on /api/v1/* (in-process, per worker)
  CORS_ORIGINS=http://localhost:5173,https://console.example.in
                              -> browser front ends on these origins may call the API
"""

from __future__ import annotations

import datetime as dt
import hmac
import json
import logging
import os
import subprocess
import threading
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager
from typing import Literal

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from app.schemas import (
    BatchIn,
    BatchOut,
    DecisionOut,
    DetachIn,
    DetachOut,
    EntityOut,
    HealthOut,
    MatchCandidate,
    MatchOut,
    PatientRecordIn,
    ReasonCount,
    RecordDetail,
    ReviewCase,
    ReviewDecisionIn,
    ReviewOut,
    ReviewResultOut,
    VersionOut,
)
from src import config
from src.adapters.base import ApiAdapter
from src.db.store import EntityNotFound, PgStore
from src.models.lgbm import Scorer
from src.models.rules import rule_reason
from src.normalization.normalize import NormRecord, normalize
from src.resolution.incremental import Decision, IncrementalResolver


class JsonFormatter(logging.Formatter):
    def format(self, record):
        base = {"ts": self.formatTime(record), "level": record.levelname, "logger": record.name}
        msg = record.getMessage()
        try:
            base.update(json.loads(msg))
        except (ValueError, TypeError):
            base["msg"] = msg
        return json.dumps(base)


handler = logging.StreamHandler()
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), handlers=[handler], force=True)
log = logging.getLogger("anvaya.api")


def commit_sha() -> str:
    sha = os.getenv("GIT_SHA", "").strip()
    if sha and sha != "unknown":
        return sha
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                              cwd=config.ROOT, timeout=2, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


STATE: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    STATE["scorer"] = Scorer.load()
    STATE["sha"] = commit_sha()
    pool = ConnectionPool(config.DATABASE_URL, min_size=1, max_size=8, open=False,
                          kwargs={"autocommit": True, "row_factory": dict_row})
    pool.open(wait=False)
    STATE["pool"] = pool
    log.info(json.dumps({"event": "startup", "commit_sha": STATE["sha"],
                         "model_version": STATE["scorer"].version,
                         "auth": bool(os.getenv("API_KEY")),
                         "rate_limit_per_minute": int(os.getenv("RATE_LIMIT_PER_MINUTE", "0") or 0)}))
    yield
    pool.close()


app = FastAPI(title="Anvaya AI", version="2.0.0", lifespan=lifespan,
              description="Patient record matching across source systems: likely matches, "
                          "incremental linking and a human review queue.")


_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
if _origins:
    app.add_middleware(CORSMiddleware, allow_origins=_origins, allow_methods=["GET", "POST", "PATCH"],
                       allow_headers=["Content-Type", "X-API-Key"])


# ------------------------------------------------------------- auth + rate limit
class RateLimiter:
    """Sliding one-minute window per client key. In-process: with several workers each
    worker enforces its own limit (put a gateway in front for a global one)."""

    def __init__(self):
        self.hits: dict[str, deque] = {}
        self.lock = threading.Lock()

    def allow(self, key: str, limit: int) -> tuple[bool, int]:
        now = time.monotonic()
        with self.lock:
            q = self.hits.setdefault(key, deque())
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= limit:
                return False, int(60 - (now - q[0])) + 1
            q.append(now)
            return True, 0


LIMITER = RateLimiter()


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        api_key = os.getenv("API_KEY", "")
        supplied = request.headers.get("x-api-key", "")
        if api_key and not hmac.compare_digest(supplied, api_key):
            return JSONResponse(status_code=401, content={"detail": "missing or invalid X-API-Key"})
        limit = int(os.getenv("RATE_LIMIT_PER_MINUTE", "0") or 0)
        if limit > 0:
            # key the bucket on the API key only when keys are enforced; otherwise a caller
            # could send a new made-up X-API-Key on every request and never be limited
            host = request.client.host if request.client else "unknown"
            client = f"key:{supplied}" if api_key else f"ip:{host}"
            ok, retry = LIMITER.allow(client, limit)
            if not ok:
                return JSONResponse(status_code=429, headers={"Retry-After": str(retry)},
                                    content={"detail": "rate limit exceeded"})
    return await call_next(request)


@app.exception_handler(psycopg.OperationalError)
@app.exception_handler(PoolTimeout)
async def db_unavailable(request: Request, exc: Exception):
    log.error(json.dumps({"event": "db_unavailable", "path": request.url.path, "error": str(exc)[:200]}))
    return JSONResponse(status_code=503, content={"detail": "database unavailable, try again later"})


@app.exception_handler(psycopg.errors.IntegrityError)
@app.exception_handler(psycopg.errors.DataError)
async def invalid_data(request: Request, exc: Exception):
    """Defence in depth: anything the database rejects as invalid data is a 422, never a 500."""
    diag = getattr(exc, "diag", None)
    constraint = getattr(diag, "constraint_name", None) if diag else None
    log.warning(json.dumps({"event": "db_rejected_input", "path": request.url.path,
                            "error": type(exc).__name__, "constraint": constraint}))
    detail = f"record rejected by data-quality rule {constraint}" if constraint else "invalid record data"
    return JSONResponse(status_code=422, content={"detail": detail})


def get_store():
    with STATE["pool"].connection(timeout=5) as conn:
        yield PgStore(conn)


# -------------------------------------------------------------------- helpers
def to_norm(body: PatientRecordIn, record_id: str) -> NormRecord:
    payload = body.model_dump(mode="json")
    rec = normalize(ApiAdapter().parse({**payload, "record_id": record_id}))
    rec.raw = payload
    return rec


def decision_out(d: Decision, body: PatientRecordIn | None = None) -> DecisionOut:
    return DecisionOut(record_id=d.record_id, entity_id=d.entity_id, action=d.action,
                       source_system=body.source_system if body else None,
                       source_record_id=body.source_record_id if body else None,
                       score=None if d.score is None else round(float(d.score), 4), reason=d.reason,
                       reviews=[ReviewOut(other_record_id=r.record_b, score=round(float(r.score), 4),
                                          reason=r.reason) for r in d.reviews],
                       model_version=STATE["scorer"].version)


def log_decision(d: Decision, source_system: str):
    log.info(json.dumps({"event": "decision", "record_id": d.record_id, "source": source_system,
                         "entity_id": d.entity_id, "action": d.action,
                         "score": None if d.score is None else round(float(d.score), 4),
                         "reason": d.reason, "reviews": len(d.reviews),
                         "model_version": STATE["scorer"].version}))


def ingest_one(store: PgStore, body: PatientRecordIn) -> Decision:
    rec = to_norm(body, "A" + uuid.uuid4().hex[:12])
    try:
        decision = IncrementalResolver(store, STATE["scorer"]).ingest(rec)
    except psycopg.errors.ForeignKeyViolation as exc:
        raise HTTPException(status_code=422,
                            detail=f"unknown source_system '{body.source_system}'") from exc
    except psycopg.errors.UniqueViolation:
        # defensive: the advisory lock serialises same-source duplicates, but never 500
        existing = store.has_record(body.source_system, body.source_record_id)
        if existing is None:
            raise
        eid = store.entity_of([existing])[existing]
        decision = Decision(existing, eid, "existing", None, "already ingested (idempotent)")
    log_decision(decision, body.source_system)
    return decision


def _num(v):
    return None if v is None or v != v else round(float(v), 4)  # NaN -> None


# --------------------------------------------------------------------- system
@app.get("/health", response_model=HealthOut, tags=["system"])
def health():
    try:
        with STATE["pool"].connection(timeout=2) as conn:
            conn.execute("SELECT 1")
        return HealthOut(status="ok", database="ok")
    except Exception:  # noqa: BLE001 - any failure means the database is not usable
        return JSONResponse(status_code=503, content={"status": "degraded", "database": "unreachable"})


@app.get("/version", response_model=VersionOut, tags=["system"])
def version():
    s = STATE["scorer"]
    return VersionOut(commit_sha=STATE["sha"], model_version=s.version,
                      normalization_version=config.NORMALIZATION_VERSION,
                      thresholds={"t_merge": s.t_merge, "t_review": s.t_review})


# ------------------------------------------------------------------- matching
@app.post("/api/v1/match", response_model=MatchOut, tags=["matching"])
def match(body: PatientRecordIn, limit: int = Query(10, ge=1, le=50),
          store: PgStore = Depends(get_store)):
    """Read-only: ranked likely matches with field-level evidence, and the decision that
    POST /records would take. Both come from ONE candidate search and scoring pass, so they
    can never contradict each other. If this source record is already stored, it is excluded
    from its own candidates and the decision is 'existing'."""
    rec = to_norm(body, "A000000000000")
    decision, scored = IncrementalResolver(store, STATE["scorer"]).evaluate(rec)
    top = scored.head(limit)
    recs = store.get_records(list(top["b"]))
    out = [MatchCandidate(
        record_id=row["b"], entity_id=row["entity_id"], source_system=recs[row["b"]].source_system,
        full_name=recs[row["b"]].full_name_norm, score=round(float(row["score"]), 4),
        evidence={"name_similarity": _num(row["name_jw"]), "token_set_similarity": _num(row["token_set"]),
                  "dob_exact": _num(row["dob_exact"]), "phone_exact": _num(row["phone_exact"]),
                  "address_similarity": _num(row["addr_sim"]), "pincode_match": _num(row["pin_match"]),
                  "insurance_distance": _num(row["ins_dist"]), "gender_agree": _num(row["gender_agree"]),
                  "email_exact": _num(row["email_exact"]), "rule_reason": rule_reason(row)})
        for _, row in top.iterrows()]
    if decision.action == "new_entity":
        decision.record_id, decision.entity_id = "(not stored)", "(new entity)"
    elif decision.action == "attach":
        decision.record_id = "(not stored)"
    return MatchOut(would_decide=decision_out(decision, body), candidates=out)


@app.post("/api/v1/records", response_model=DecisionOut, status_code=201, tags=["matching"])
def ingest(body: PatientRecordIn, store: PgStore = Depends(get_store)):
    """Ingest one record and assign it to an entity in one transaction (idempotent on
    source_system + source_record_id: repeats return the existing assignment with 200)."""
    d = ingest_one(store, body)
    if d.action == "existing":
        return JSONResponse(status_code=200, content=decision_out(d, body).model_dump())
    return decision_out(d, body)


@app.post("/api/v1/batches", response_model=BatchOut, tags=["matching"])
def ingest_batch(body: BatchIn, store: PgStore = Depends(get_store)):
    """Late-arriving batch: records are linked in record_date order (undated last), one
    transaction each, against existing entities and earlier records of the same batch."""
    ordered = sorted(body.records, key=lambda r: (r.record_date is None, r.record_date or dt.date.min,
                                                  r.source_record_id))
    decisions = [decision_out(ingest_one(store, r), r) for r in ordered]
    counts: dict[str, int] = {}
    for d in decisions:
        counts[d.action] = counts.get(d.action, 0) + 1
    return BatchOut(decisions=decisions, counts=counts)


# ------------------------------------------------------------ records/entities
@app.get("/api/v1/records/{record_id}", response_model=RecordDetail, tags=["records"])
def record_detail(record_id: str, store: PgStore = Depends(get_store)):
    """A stored record: raw payload as received, normalised fields, and its current entity."""
    row = store.get_record_detail(record_id)
    if row is None:
        raise HTTPException(status_code=404, detail="record not found")
    return row


@app.post("/api/v1/records/{record_id}/detach", response_model=DetachOut, tags=["records"])
def detach(record_id: str, body: DetachIn, store: PgStore = Depends(get_store)):
    """Manual split (unmerge): move one wrongly linked record into a new entity of its own.
    Audited; the old entity keeps its id and its other records."""
    try:
        return store.detach_record(record_id, body.reason)
    except KeyError:
        raise HTTPException(status_code=404, detail="record not found") from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@app.get("/api/v1/entities/{entity_id}/records", response_model=EntityOut, tags=["entities"])
def entity_records(entity_id: str, store: PgStore = Depends(get_store)):
    """An entity and its records. A merged entity id resolves (through any chain of merges)
    to the surviving entity, whose records are returned."""
    # one REPEATABLE READ snapshot, so a merge committed between these reads cannot produce
    # status="active" together with a merged_into
    with store.conn.transaction():
        store.conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        ent = store.conn.execute("SELECT * FROM patient_entities WHERE entity_id = %s",
                                 (entity_id,)).fetchone()
        if ent is None:
            raise HTTPException(status_code=404, detail="entity not found")
        try:
            target = store.active_entity(entity_id)
        except EntityNotFound:
            raise HTTPException(status_code=404, detail="entity not found") from None
        rows = store.conn.execute(
            """SELECT l.record_id, s.source_system, s.source_record_id, n.full_name_norm AS full_name,
                      n.dob, l.match_score, l.decided_by
               FROM entity_links l
               JOIN source_records s USING (record_id)
               JOIN normalized_records n USING (record_id)
               WHERE l.entity_id = %s ORDER BY l.record_id""", (target,)).fetchall()
    return EntityOut(entity_id=entity_id, status=ent["status"],
                     merged_into=target if target != entity_id else None, records=rows)


# -------------------------------------------------------------------- reviews
@app.get("/api/v1/reviews", response_model=list[ReviewCase], tags=["reviews"])
def reviews(limit: int = Query(50, ge=1, le=500),
            status: Literal["pending", "accepted", "rejected"] = "pending",
            reason: str | None = Query(None, max_length=120),
            min_score: float | None = Query(None, ge=0, le=1),
            max_score: float | None = Query(None, ge=0, le=1),
            sort: Literal["oldest", "score_desc", "score_asc"] = "oldest",
            store: PgStore = Depends(get_store)):
    """Review cases with a compact summary of both records, filterable by reason and score."""
    return store.list_reviews(limit, status, reason, min_score, max_score, sort)


@app.get("/api/v1/reviews/reasons", response_model=list[ReasonCount], tags=["reviews"])
def review_reasons(store: PgStore = Depends(get_store)):
    """Pending cases per reason (for triage)."""
    return store.review_reasons()


@app.patch("/api/v1/reviews/{review_id}", response_model=ReviewResultOut, tags=["reviews"])
def resolve_review(review_id: int, body: ReviewDecisionIn, store: PgStore = Depends(get_store)):
    try:
        return store.resolve_review(review_id, accept=body.decision == "accept")
    except KeyError:
        raise HTTPException(status_code=404, detail="review not found") from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
