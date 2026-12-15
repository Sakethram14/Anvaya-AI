"""Matching rules: rule baseline, features, conflict rules and grouping."""

import pandas as pd

from src.features.similarity import FEATURES, pair_features
from src.models.rules import rule_decisions
from src.resolution.conflicts import ClusterSummary, looks_like_twins
from src.resolution.resolve import resolve


def feats(a, b):
    pairs = pd.DataFrame({"a": [a.record_id], "b": [b.record_id]})
    return pair_features({a.record_id: a, b.record_id: b}, pairs)


def test_feature_vector_has_all_features_and_nan_for_missing(rec):
    a = rec("R0000001")
    b = rec("R0000002", phone=None, insurance=None)
    f = feats(a, b)
    assert list(f.columns) == FEATURES
    assert pd.isna(f["phone_exact"].iloc[0]) and pd.isna(f["ins_dist"].iloc[0])
    assert f["dob_exact"].iloc[0] == 1.0


def test_rule_baseline_matches_known_duplicate(rec):
    a = rec("R0000001", name="Srinivas Reddy")
    b = rec("R0000002", name="Sreenivas Reddy", phone=None)
    assert rule_decisions(feats(a, b)).iloc[0] == 1  # same DOB + near-identical name


def test_rule_baseline_misses_abbreviated_middle_name(rec):
    # Known baseline weakness the learned model fixes (documented in docs/evaluation.md)
    a = rec("R0000001", name="Srinivas Kumar Reddy", phone=None)
    b = rec("R0000002", name="Sreenivas K Reddy", phone=None)
    assert rule_decisions(feats(a, b)).iloc[0] == 0


def test_rule_baseline_veto_on_conflicting_identifiers(rec):
    a = rec("R0000001", insurance="019301")
    b = rec("R0000002", dob="1950-02-03", insurance="774402")
    assert rule_decisions(feats(a, b)).iloc[0] == 0


def test_insurance_adjacent_swap_counts_as_one_edit(rec):
    a = rec("R0000001", insurance="019301")
    b = rec("R0000002", insurance="091301")
    assert feats(a, b)["ins_dist"].iloc[0] == 1.0
    assert ClusterSummary.of([a]).conflicts_with(ClusterSummary.of([b])) is None


def test_twins_detected_and_not_merged(rec):
    a = rec("R0000001", name="Karthik Ramesh", dob="2010-04-05", insurance=None)
    b = rec("R0000002", name="Kavya Ramesh", dob="2010-04-05", insurance=None, gender=None)
    assert looks_like_twins(a, b)
    scored = pd.DataFrame({"a": ["R0000001"], "b": ["R0000002"], "score": [0.95]})
    entity_of, reviews = resolve({a.record_id: a, b.record_id: b}, scored, 0.75, 0.1)
    assert entity_of["R0000001"] != entity_of["R0000002"]
    assert reviews and "twins" in reviews[0].reason


def test_same_person_with_middle_name_and_initial_is_not_a_twin(rec):
    a = rec("R0000001", name="Rekha Devi Pawar", dob="1998-02-15")
    b = rec("R0000002", name="Rekha P", dob="1998-02-15")
    assert not looks_like_twins(a, b)


def test_transitive_conflict_keeps_entities_apart(rec):
    # A resembles both B and C, but B and C have different dates of birth.
    a = rec("R0000001", name="S Kumar", dob=None, insurance=None)
    b = rec("R0000002", name="Suresh Kumar", dob="1980-01-05", insurance=None)
    c = rec("R0000003", name="Sanjay Kumar", dob="1992-07-09", insurance=None)
    recs = {r.record_id: r for r in (a, b, c)}
    scored = pd.DataFrame({"a": ["R0000001", "R0000001"], "b": ["R0000002", "R0000003"],
                           "score": [0.98, 0.94]})
    entity_of, reviews = resolve(recs, scored, 0.75, 0.1)
    assert entity_of["R0000001"] == entity_of["R0000002"]
    assert entity_of["R0000003"] != entity_of["R0000002"]
    assert reviews[0].reason == "dates of birth disagree"
    naive, _ = resolve(recs, scored, 0.75, 0.1, conflict_aware=False)
    assert len(set(naive.values())) == 1  # naive transitive closure merges all three


def test_every_record_gets_exactly_one_entity(rec):
    recs = {f"R{i:07d}": rec(f"R{i:07d}") for i in range(1, 5)}
    scored = pd.DataFrame({"a": ["R0000001"], "b": ["R0000002"], "score": [0.99]})
    entity_of, _ = resolve(recs, scored, 0.75, 0.1)
    assert set(entity_of) == set(recs)
    assert entity_of["R0000001"] == entity_of["R0000002"] == "E-R0000001"
