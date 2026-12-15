"""Level 1 deterministic rule baseline. Deliberately sensible, not deliberately weak:
it is the baseline the final metric is reported against."""

from __future__ import annotations

import numpy as np
import pandas as pd

RULES_VERSION = "rules_v1"


def rule_decisions(f: pd.DataFrame) -> pd.Series:
    """1 = match, 0 = no match, for each feature row."""
    veto = (
        (f["gender_agree"] == 0)
        | ((f["dob_diff_days"] > 400) & (f["dob_swap"] != 1))
        | (f["ins_dist"] >= 2)
        | (f["year_diff"] > 2)
    )
    match = (
        ((f["phone_exact"] == 1) & (f["token_set"] >= 0.85))
        | ((f["dob_exact"] == 1) & (f["best_token_avg"] >= 0.90))
        | ((f["dob_swap"] == 1) & (f["best_token_avg"] >= 0.92))
        | ((f["ins_dist"] == 0) & (f["token_set"] >= 0.85) & ~(f["year_diff"] > 1))
    )
    return (match & ~veto).astype(int)


def rule_reason(f: pd.Series) -> str:
    """Human-readable reason for one pair (used in API evidence). Uses exactly the vetoes and
    conditions of rule_decisions, so a positive reason is shown only when the rules match."""
    def g(key, default=np.nan):
        v = f.get(key, default)
        return default if v is None else v

    if g("gender_agree") == 0:
        return "veto: gender conflict"
    if g("dob_diff_days") > 400 and g("dob_swap") != 1:
        return "veto: dates of birth far apart"
    if g("ins_dist") >= 2:
        return "veto: insurance numbers differ"
    if g("year_diff") > 2:
        return "veto: birth years far apart"
    if g("phone_exact") == 1 and g("token_set", 0) >= 0.85:
        return "phone and name agree"
    if g("dob_exact") == 1 and g("best_token_avg", 0) >= 0.90:
        return "date of birth and name agree"
    if g("dob_swap") == 1 and g("best_token_avg", 0) >= 0.92:
        return "date of birth matches with day/month swapped, name agrees"
    if g("ins_dist") == 0 and g("token_set", 0) >= 0.85 and not g("year_diff") > 1:
        return "insurance number and name agree"
    return "no rule fired"
