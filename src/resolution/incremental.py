"""Incremental linking: attach new records to existing entities without rerunning
the batch pipeline.

The resolver is storage-agnostic. InMemoryStore backs the offline evaluation;
src/db/store.py (PgStore) backs the API with the same logic and indexed SQL.

Decision per new record (records processed in arrival order):
  * the best compatible entity scoring >= t_merge  -> attach; other strong entities
    (>= t_merge) are queued as "possible duplicate entities"
  * strong candidates that all conflict, or no strong candidate but a conflict-free
    one in [t_review, t_merge)                     -> new singleton entity + review item
  * nothing above t_review                          -> new singleton entity
Review-queue hygiene: at most one review-band item per record, none once the record has
attached, and weak "known genders differ" conflicts are not queued (they were 2% true).

Concurrency (PgStore): ingest() runs decide + save inside ONE transaction that first
takes advisory locks on the record's blocking keys, so two records of the same person
arriving at the same time are serialised and the second one sees the first.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from typing import Protocol

import pandas as pd

from src.blocking.keys import PASS_CAPS, REFINE_BY, blocking_keys, lookup_keys, refine_value
from src.features.similarity import pair_features
from src.models.lgbm import Scorer
from src.normalization.normalize import NormRecord
from src.resolution.conflicts import ClusterSummary
from src.resolution.resolve import GENDER_REVIEW_MIN_SCORE, ReviewItem, entity_id_for

MAX_BAND_REVIEWS_PER_RECORD = 1


@dataclass
class Decision:
    record_id: str
    entity_id: str
    action: str                  # attach | new_entity | existing
    score: float | None
    reason: str
    reviews: list[ReviewItem] = field(default_factory=list)
    evidence: dict = field(default_factory=dict)


class Store(Protocol):
    def atomic(self, rec: NormRecord): ...
    def has_record(self, source_system: str, source_record_id: str) -> str | None: ...
    def candidate_ids(self, rec: NormRecord) -> list[str]: ...
    def get_records(self, ids: list[str]) -> dict[str, NormRecord]: ...
    def entity_of(self, ids: list[str]) -> dict[str, str]: ...
    def members_batch(self, entity_ids: list[str]) -> dict[str, list[NormRecord]]: ...
    def save(self, rec: NormRecord, decision: Decision, model_version: str) -> Decision: ...


def capped_lookup(ids: list[str], rec: NormRecord, key_type: str, records) -> list[str]:
    """Apply the per-pass cap, refining an oversized block by its secondary attribute."""
    cap = PASS_CAPS[key_type]
    if len(ids) <= cap:
        return ids
    how = REFINE_BY.get(key_type)
    val = refine_value(rec, how)
    if val is None:
        return []
    sub = [i for i in ids if refine_value(records[i], how) == val]
    return sub if len(sub) <= cap else []


class InMemoryStore:
    def __init__(self, records: dict[str, NormRecord], entity_of: dict[str, str]):
        self.records = dict(records)
        self._entity = dict(entity_of)
        self._members: dict[str, list[str]] = {}
        for rid, eid in self._entity.items():
            self._members.setdefault(eid, []).append(rid)
        self._keys: dict[tuple[str, str], list[str]] = {}
        for rid, r in self.records.items():
            for k in blocking_keys(r):
                self._keys.setdefault(k, []).append(rid)
        self._by_source = {(r.source_system, r.source_record_id): rid for rid, r in self.records.items()}

    def atomic(self, rec):
        return contextlib.nullcontext()

    def has_record(self, source_system, source_record_id):
        return self._by_source.get((source_system, source_record_id))

    def candidate_ids(self, rec):
        out: set[str] = set()
        for k, v in lookup_keys(rec):
            out.update(capped_lookup(self._keys.get((k, v), []), rec, k, self.records))
        out.discard(rec.record_id)
        return sorted(out)

    def get_records(self, ids):
        return {i: self.records[i] for i in ids}

    def entity_of(self, ids):
        return {i: self._entity[i] for i in ids}

    def members_batch(self, entity_ids):
        return {e: [self.records[i] for i in self._members.get(e, [])] for e in entity_ids}

    def save(self, rec, decision, model_version):
        self.records[rec.record_id] = rec
        self._entity[rec.record_id] = decision.entity_id
        self._members.setdefault(decision.entity_id, []).append(rec.record_id)
        self._by_source[(rec.source_system, rec.source_record_id)] = rec.record_id
        for k in blocking_keys(rec):
            self._keys.setdefault(k, []).append(rec.record_id)
        return decision

    @property
    def assignments(self) -> dict[str, str]:
        return dict(self._entity)


EVIDENCE_FIELDS = ("name_jw", "token_set", "dob_exact", "phone_exact", "addr_sim", "pin_match",
                   "ins_dist", "gender_agree", "email_exact")


class IncrementalResolver:
    def __init__(self, store: Store, scorer: Scorer):
        self.store = store
        self.scorer = scorer

    def score_candidates(self, rec: NormRecord) -> pd.DataFrame:
        """Candidate records with scores, entity ids and features (read-only)."""
        ids = self.store.candidate_ids(rec)
        if not ids:
            return pd.DataFrame(columns=["a", "b", "score", "entity_id"])
        recs = self.store.get_records(ids)
        recs[rec.record_id] = rec
        pairs = pd.DataFrame({"a": rec.record_id, "b": ids})
        out = pd.concat([pairs, pair_features(recs, pairs)], axis=1)
        out["score"] = self.scorer.score(out)
        ent = self.store.entity_of(ids)
        out["entity_id"] = out["b"].map(ent)
        return out.sort_values(["score", "b"], ascending=[False, True]).reset_index(drop=True)

    def decide_from_scores(self, rec: NormRecord, scored: pd.DataFrame) -> Decision:
        t_merge, t_review = self.scorer.t_merge, self.scorer.t_review
        mine = ClusterSummary.of([rec])
        reviews: list[ReviewItem] = []
        attach_to, attach_score, attach_row = None, None, None
        band_items = 0
        best = pd.DataFrame()
        if len(scored):
            best = (scored.groupby("entity_id", sort=False).first()
                    .sort_values("score", ascending=False))
            best = best[best["score"] >= t_review]
        members = self.store.members_batch(list(best.index)) if len(best) else {}
        for eid, row in best.iterrows():
            s = float(row["score"])
            conflict = ClusterSummary.of(members.get(eid, [])).conflicts_with(mine)
            if s >= t_merge and conflict is None and attach_to is None:
                attach_to, attach_score, attach_row = eid, s, row
            elif s >= t_merge:
                if conflict == "known genders differ" and s < GENDER_REVIEW_MIN_SCORE:
                    continue
                reasons = conflict or "another strong entity: possible duplicate entities"
                reviews.append(ReviewItem(rec.record_id, row["b"], s, reasons))
            elif conflict is None and attach_to is None and band_items < MAX_BAND_REVIEWS_PER_RECORD:
                reviews.append(ReviewItem(rec.record_id, row["b"], s, "score in review band"))
                band_items += 1
        if attach_to is not None:
            ev = {k: (None if pd.isna(attach_row[k]) else float(attach_row[k])) for k in EVIDENCE_FIELDS}
            return Decision(rec.record_id, attach_to, "attach", attach_score,
                            f"matched {attach_row['b']} with score {attach_score:.3f}", reviews, ev)
        top = float(scored["score"].iloc[0]) if len(scored) else None
        reason = "no candidate above review threshold" if not reviews else "uncertain: sent to review"
        return Decision(rec.record_id, entity_id_for([rec.record_id]), "new_entity", top, reason, reviews)

    def evaluate(self, rec: NormRecord, score_existing: bool = True) -> tuple[Decision, pd.DataFrame]:
        """Read-only: the decision ingest() would take, and the scored candidates it is based on.
        If (source_system, source_record_id) is already stored, the stored record is excluded
        from the candidates and the decision is 'existing'."""
        existing = self.store.has_record(rec.source_system, rec.source_record_id)
        if existing is not None:
            eid = self.store.entity_of([existing])[existing]
            decision = Decision(existing, eid, "existing", None, "already ingested (idempotent)")
            if not score_existing:
                return decision, pd.DataFrame(columns=["a", "b", "score", "entity_id"])
            rec.record_id = existing  # so the stored copy is not offered as its own match
            return decision, self.score_candidates(rec)
        scored = self.score_candidates(rec)
        return self.decide_from_scores(rec, scored), scored

    def ingest(self, rec: NormRecord) -> Decision:
        with self.store.atomic(rec):
            decision, _ = self.evaluate(rec, score_existing=False)
            if decision.action != "existing":
                decision = self.store.save(rec, decision, self.scorer.version)
        return decision
