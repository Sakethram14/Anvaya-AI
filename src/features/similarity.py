"""Pairwise similarity features (21). Missing information is NaN, never 0,
so the model can tell "different" apart from "unknown"."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
from rapidfuzz import fuzz
from rapidfuzz.distance import OSA, JaroWinkler

from src.features.name_stats import NameStats, default_stats, name_key
from src.normalization.normalize import NICK_TO_CANON, NormRecord

FEATURES = [
    "name_jw",            # Jaro-Winkler on the full normalised name
    "token_set",          # order-free token-set similarity (handles swapped name parts)
    "best_token_avg",     # mean best-match similarity of each name token
    "min_best_token",     # worst-matched token's best similarity (twins differ here)
    "phon_overlap",       # share of phonetic keys in common
    "initials_compat",    # initials consistent with the other record's tokens
    "nickname_match",     # tokens match only through the nickname dictionary
    "dob_exact",
    "dob_swap",           # day/month swapped reading matches
    "dob_diff_days",      # smallest difference over both readings (capped)
    "dob_placeholder_any",
    "year_diff",          # birth-year difference (works with age-only records)
    "phone_exact",
    "addr_sim",
    "pin_match",
    "ins_dist",           # edit distance (adjacent swap = 1) of partial insurance numbers, capped at 3
    "gender_agree",
    "missing_count",      # fields missing on either side (0-5)
    "email_exact",        # fifth source's extra field (NaN unless both records carry one)
    "shared_token_idf",   # rarity of the name tokens both records share (sum of IDF)
    "name_commonness",    # log frequency of the more common of the two full names
]

NAN = math.nan


def _variants(token: str) -> list[str]:
    return [token, *sorted(NICK_TO_CANON.get(token, ()))]


def _best(token: str, others: list[str]) -> float:
    return max((JaroWinkler.similarity(v, o) for v in _variants(token) for o in others), default=0.0)


def _years(r: NormRecord) -> list[int]:
    if r.birth_year is None:
        return []
    return [r.birth_year, r.birth_year - 1] if r.birth_year_approx else [r.birth_year]


def pair_vector(a: NormRecord, b: NormRecord, stats: NameStats | None = None) -> list[float]:
    stats = stats or default_stats()
    # ---- names
    if a.full_name_norm and b.full_name_norm:
        name_jw = JaroWinkler.similarity(a.full_name_norm, b.full_name_norm)
        token_set = fuzz.token_set_ratio(" ".join(a.full_tokens), " ".join(b.full_tokens)) / 100.0
    else:
        name_jw = token_set = NAN
    if a.full_tokens and b.full_tokens:
        ba = [_best(t, b.canon_tokens) for t in a.full_tokens]
        bb = [_best(t, a.canon_tokens) for t in b.full_tokens]
        best_avg = (sum(ba) / len(ba) + sum(bb) / len(bb)) / 2
        min_best = min(min(ba), min(bb))
        nick = 0.0
        for t in a.full_tokens:
            for u in b.full_tokens:
                if t != u and (set(_variants(t)) & set(_variants(u))):
                    nick = 1.0
    else:
        best_avg = min_best = nick = NAN
    if a.pkeys and b.pkeys:
        phon = len(set(a.pkeys) & set(b.pkeys)) / min(len(a.pkeys), len(b.pkeys))
    else:
        phon = NAN
    sa = [t for t in a.name_tokens if len(t) == 1]
    sb = [t for t in b.name_tokens if len(t) == 1]
    if sa or sb:
        fa = {t[0] for t in a.name_tokens}
        fb = {t[0] for t in b.name_tokens}
        init = float(all(t in fb for t in sa) and all(t in fa for t in sb))
    else:
        init = NAN
    # ---- dates
    if a.dob and b.dob:
        dob_exact = float(a.dob == b.dob)
        swap = float(not dob_exact and (a.dob == b.dob_alt or a.dob_alt == b.dob))
        diffs = [abs((x - y).days) for x in (a.dob, a.dob_alt) for y in (b.dob, b.dob_alt) if x and y]
        dob_diff = float(min(min(diffs), 3650))
    else:
        dob_exact = swap = dob_diff = NAN
    placeholder = float(a.dob_is_placeholder or b.dob_is_placeholder)
    ya, yb = _years(a), _years(b)
    year_diff = float(min(abs(x - y) for x in ya for y in yb)) if ya and yb else NAN
    # ---- contact
    phone = float(a.phone == b.phone) if a.phone and b.phone else NAN
    addr = fuzz.token_set_ratio(a.address_norm, b.address_norm) / 100.0 \
        if a.address_norm and b.address_norm else NAN
    pin = float(a.pincode == b.pincode) if a.pincode and b.pincode else NAN
    ins = float(min(OSA.distance(a.insurance, b.insurance), 3)) \
        if a.insurance and b.insurance else NAN
    gender = float(a.gender == b.gender) if a.gender != "U" and b.gender != "U" else NAN
    missing = sum([
        a.birth_year is None or b.birth_year is None,
        not (a.phone and b.phone),
        not (a.address_norm and b.address_norm),
        not (a.pincode and b.pincode),
        not (a.insurance and b.insurance),
    ])
    email = float(a.email == b.email) if a.email and b.email else NAN
    shared = set(a.canon_tokens) & set(b.canon_tokens)
    shared_idf = sum(stats.idf(t) for t in shared) if a.full_tokens and b.full_tokens else NAN
    if name_key(a) and name_key(b):
        commonness = math.log1p(max(stats.name_df_of(a), stats.name_df_of(b)))
    else:
        commonness = NAN
    return [name_jw, token_set, best_avg, min_best, phon, init, nick, dob_exact, swap, dob_diff,
            placeholder, year_diff, phone, addr, pin, ins, gender, float(missing),
            email, shared_idf, commonness]


def pair_features(records: dict[str, NormRecord], pairs: pd.DataFrame,
                  stats: NameStats | None = None) -> pd.DataFrame:
    """pairs: DataFrame with columns a, b (record ids). Returns the feature columns."""
    stats = stats or default_stats()
    rows = [pair_vector(records[a], records[b], stats)
            for a, b in zip(pairs["a"], pairs["b"], strict=True)]
    return pd.DataFrame(np.array(rows, dtype=float).reshape(-1, len(FEATURES)),
                        columns=FEATURES, index=pairs.index)
