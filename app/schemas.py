"""Request and response models (validated by Pydantic; documented in /docs)."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PatientRecordIn(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"example": {
        "source_system": "clinic", "source_record_id": "CLN-900001",
        "full_name": "Sreenivas K Reddy", "date_of_birth": "15/06/1987", "gender": "M",
        "phone": "98450 12345", "address": "12, Gandhi Road, Anna Nagar, Chennai",
        "pincode": "600040", "insurance_partial": "019301", "record_date": "2026-12-15"}})

    source_system: str = Field(pattern=r"^[a-z][a-z0-9_]{1,30}$")
    source_record_id: str = Field(min_length=1, max_length=64)
    full_name: str | None = Field(default=None, max_length=200)
    date_of_birth: str | None = Field(
        default=None, max_length=20,
        description="YYYY-MM-DD, DD/MM/YYYY, DD-MM-YYYY, MM-DD-YYYY, DD-Mon-YYYY ... The source "
                    "system's own format is tried first; an ambiguous day/month keeps both readings. "
                    "Unparseable or impossible dates are ignored (kept in the raw payload).")
    age: int | None = Field(default=None, ge=0, le=120)
    gender: str | None = Field(default=None, max_length=10)
    phone: str | None = Field(default=None, max_length=20)
    address: str | None = Field(default=None, max_length=300)
    pincode: str | None = Field(
        default=None, max_length=20,
        description="Dirty values are accepted: '600 040' -> 600040; anything that is not a valid "
                    "6-digit PIN is ignored, and a PIN written inside the address is used instead.")
    insurance_partial: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=120,
                              description="Malformed emails are ignored for matching (kept raw).")
    record_date: dt.date | None = Field(default=None, description="Defaults to today")

    @model_validator(mode="after")
    def enough_to_match(self):
        if not (self.full_name or self.phone or self.date_of_birth or self.insurance_partial):
            raise ValueError("need at least one of full_name, phone, date_of_birth, insurance_partial")
        return self


class Evidence(BaseModel):
    name_similarity: float | None
    token_set_similarity: float | None
    dob_exact: float | None
    phone_exact: float | None
    address_similarity: float | None
    pincode_match: float | None
    insurance_distance: float | None
    gender_agree: float | None
    email_exact: float | None = None  # only set when both records carry an email (tpa feed)
    rule_reason: str


class MatchCandidate(BaseModel):
    record_id: str
    entity_id: str | None
    source_system: str
    full_name: str | None
    score: float
    evidence: Evidence


class ReviewOut(BaseModel):
    other_record_id: str
    score: float
    reason: str


class DecisionOut(BaseModel):
    record_id: str
    source_system: str | None = None      # echo of the input, so batch rows can be matched up
    source_record_id: str | None = None
    entity_id: str
    action: Literal["attach", "new_entity", "existing"]
    score: float | None
    reason: str
    reviews: list[ReviewOut] = []
    model_version: str


class MatchOut(BaseModel):
    would_decide: DecisionOut
    candidates: list[MatchCandidate]


class BatchIn(BaseModel):
    records: list[PatientRecordIn] = Field(min_length=1, max_length=1000)


class BatchOut(BaseModel):
    decisions: list[DecisionOut]
    counts: dict[str, int]


class EntityRecord(BaseModel):
    record_id: str
    source_system: str
    source_record_id: str
    full_name: str | None
    dob: dt.date | None
    match_score: float | None
    decided_by: str


class EntityOut(BaseModel):
    entity_id: str
    status: str
    merged_into: str | None
    records: list[EntityRecord]


class RecordSummary(BaseModel):
    record_id: str
    source_system: str
    full_name: str | None
    dob: dt.date | None
    birth_year: int | None
    gender: str
    phone: str | None
    pincode: str | None
    insurance_partial: str | None
    email: str | None
    entity_id: str | None


class ReviewCase(BaseModel):
    review_id: int
    record_a: str
    record_b: str
    score: float
    reason: str
    status: str
    created_at: dt.datetime
    record_a_summary: RecordSummary
    record_b_summary: RecordSummary


class ReasonCount(BaseModel):
    reason: str
    pending: int


class RecordDetail(BaseModel):
    record_id: str
    source_system: str
    source_record_id: str
    record_date: dt.date | None
    ingested_at: dt.datetime
    raw_payload: dict
    full_name_norm: str | None
    name_tokens: list[str]
    dob: dt.date | None
    dob_alt: dt.date | None
    dob_is_placeholder: bool
    birth_year: int | None
    gender: str
    phone: str | None
    pincode: str | None
    address_norm: str | None
    insurance_partial: str | None
    email: str | None
    normalization_version: str
    entity_id: str | None
    match_score: float | None
    decided_by: str | None
    model_version: str | None
    assigned_at: dt.datetime | None


class DetachIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class DetachOut(BaseModel):
    record_id: str
    from_entity: str
    to_entity: str


class ReviewDecisionIn(BaseModel):
    decision: Literal["accept", "reject"]


class ReviewResultOut(BaseModel):
    review_id: int
    status: str
    entity_id: str | None
    merged: str | None


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["ok", "unreachable"]


class VersionOut(BaseModel):
    commit_sha: str
    model_version: str
    normalization_version: str
    thresholds: dict[str, float]
