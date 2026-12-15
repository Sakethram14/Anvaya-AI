"""Cluster summaries and the conflict rules that block unsafe merges.

A merge is refused when the two clusters disagree on something a real person
cannot change: known gender, date of birth (beyond typos, day/month swaps and
placeholder dates), insurance number (beyond a one-character typo or one swap of
adjacent characters), or when
they look like twins (same date of birth, a shared name token, but a given
name that matches nothing in the other cluster).

Changed phones and old addresses are NOT conflicts: people move and change numbers.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from rapidfuzz.distance import OSA, JaroWinkler

from src.normalization.dictionaries import OPTIONAL_NAME_TOKENS
from src.normalization.normalize import NICK_TO_CANON, NormRecord, phonetic

OPTIONAL_TOKENS = OPTIONAL_NAME_TOKENS

TWIN_NAME_THRESHOLD = 0.80
MAX_TWIN_CHECK = 25  # members compared per side for the twin rule


def _dob_compatible(x: dt.date, y: dt.date) -> bool:
    if x == y or abs((x - y).days) <= 3:
        return True
    if x.year == y.year and x.month == y.day and x.day == y.month:  # day/month swap
        return True
    return (x.month, x.day) == (y.month, y.day) and abs(x.year - y.year) <= 1  # year typo


def _token_matches(tok: str, others: list[str], other_initials: set[str]) -> bool:
    """A token is accounted for if the other record has a similar or same-sounding
    token, a nickname of it, an initial standing for it, or if it is an optional middle name."""
    if tok in OPTIONAL_TOKENS or tok[0] in other_initials:
        return True
    variants = [tok, *NICK_TO_CANON.get(tok, ())]
    for v in variants:
        pv = phonetic(v)
        for o in others:
            if (JaroWinkler.similarity(v, o) >= TWIN_NAME_THRESHOLD or phonetic(o) == pv
                    or v in NICK_TO_CANON.get(o, ())):
                return True
    return False


def looks_like_twins(a: NormRecord, b: NormRecord) -> bool:
    if not (a.dob and b.dob) or a.dob != b.dob or a.dob_is_placeholder:
        return False
    if len(a.full_tokens) < 2 or len(b.full_tokens) < 2:
        return False
    shared = set(a.canon_tokens) & set(b.canon_tokens)
    if not shared:
        return False
    a_init = {t for t in a.name_tokens if len(t) == 1}
    b_init = {t for t in b.name_tokens if len(t) == 1}
    a_unmatched = [t for t in a.full_tokens
                   if t not in shared and not _token_matches(t, b.canon_tokens, b_init)]
    b_unmatched = [t for t in b.full_tokens
                   if t not in shared and not _token_matches(t, a.canon_tokens, a_init)]
    return bool(a_unmatched) and bool(b_unmatched)


@dataclass
class ClusterSummary:
    genders: set = field(default_factory=set)
    dobs: set = field(default_factory=set)       # real (non-placeholder) dates of birth
    years: set = field(default_factory=set)      # birth years incl. placeholder / age-only
    insurances: set = field(default_factory=set)
    members: list = field(default_factory=list)

    @classmethod
    def of(cls, records: list[NormRecord]) -> "ClusterSummary":
        s = cls()
        for r in records:
            s.add(r)
        return s

    def add(self, r: NormRecord):
        if r.gender in ("M", "F", "O"):
            self.genders.add(r.gender)
        if r.dob and not r.dob_is_placeholder:
            self.dobs.add(r.dob)
        if r.birth_year is not None:
            self.years.add(r.birth_year)
            if r.birth_year_approx:
                self.years.add(r.birth_year - 1)
        if r.insurance:
            self.insurances.add(r.insurance)
        self.members.append(r)

    def merge(self, other: "ClusterSummary") -> "ClusterSummary":
        return ClusterSummary(self.genders | other.genders, self.dobs | other.dobs,
                              self.years | other.years, self.insurances | other.insurances,
                              self.members + other.members)

    def conflicts_with(self, other: "ClusterSummary") -> str | None:
        if self.genders and other.genders and self.genders.isdisjoint(other.genders):
            return "known genders differ"
        if self.dobs and other.dobs:
            if not any(_dob_compatible(x, y) for x in self.dobs for y in other.dobs):
                return "dates of birth disagree"
        elif self.years and other.years:
            if min(abs(x - y) for x in self.years for y in other.years) > 1:
                return "birth years disagree"
        if self.insurances and other.insurances:
            if min(OSA.distance(x, y) for x in self.insurances for y in other.insurances) >= 2:
                return "insurance numbers disagree"
        for x in self.members[:MAX_TWIN_CHECK]:
            for y in other.members[:MAX_TWIN_CHECK]:
                if looks_like_twins(x, y):
                    return "possible twins: same date of birth, different given name"
        return None
