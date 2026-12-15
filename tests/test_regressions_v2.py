"""Regression tests for every bug fixed in v2 (see AI_USAGE.md / docs/evaluation.md)."""

from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest

from src.adapters.base import ApiAdapter
from src.blocking.candidates import candidate_pairs
from src.blocking.keys import lookup_keys
from src.data_generation import vocab
from src.evaluation.metrics import pairwise_scores
from src.normalization import dictionaries as D
from src.normalization import normalize as N
from src.resolution.resolve import resolve


def api(**kw):
    row = {"record_id": "A000000000001", "source_system": kw.pop("source_system", "clinic"),
           "source_record_id": "X-1", **kw}
    return N.normalize(ApiAdapter().parse(row))


# ---------------------------------------------------------------- P0: dates
def test_api_ambiguous_numeric_dob_keeps_swapped_reading():
    r = api(date_of_birth="05/08/1990")
    assert (r.dob, r.dob_alt) == (dt.date(1990, 8, 5), dt.date(1990, 5, 8))


def test_api_month_name_dob_has_no_swapped_reading():
    r = api(date_of_birth="05-Aug-1990")
    assert r.dob == dt.date(1990, 8, 5) and r.dob_alt is None


def test_api_parses_lab_month_first_dates():
    assert api(date_of_birth="06-15-1987").dob == dt.date(1987, 6, 15)  # unambiguous
    r = api(date_of_birth="06-05-1987", source_system="lab")             # lab hint: month first
    assert (r.dob, r.dob_alt) == (dt.date(1987, 6, 5), dt.date(1987, 5, 6))
    r = api(date_of_birth="06-05-1987", source_system="pharmacy")        # pharmacy: day first
    assert (r.dob, r.dob_alt) == (dt.date(1987, 5, 6), dt.date(1987, 6, 5))


def test_no_hard_coded_2026_upper_bound(monkeypatch):
    monkeypatch.setattr(N, "today", lambda: dt.date(2027, 6, 1))
    r = api(date_of_birth="2027-03-01", record_date="2027-05-01")
    assert r.dob == dt.date(2027, 3, 1) and r.birth_year == 2027
    r = api(full_name="Baby Girl", age=0, record_date="2027-05-01")
    assert r.birth_year == 2027 and r.birth_year_approx


def test_future_dob_is_still_rejected():
    assert api(date_of_birth=(dt.date.today() + dt.timedelta(days=30)).isoformat()).dob is None


def test_age_without_record_date_uses_today():
    r = api(full_name="Some One", age=30)
    assert r.birth_year == dt.date.today().year - 30


# ------------------------------------------------- P0: data that crashed the DB
@pytest.mark.parametrize("raw,expected", [("not-an-email", None), ("a@b", None), ("x y@z.in", None),
                                          (" Ravi.K@Example.IN ", "ravi.k@example.in")])
def test_email_is_validated_like_the_database(raw, expected):
    assert api(full_name="Ravi K", email=raw).email == expected


@pytest.mark.parametrize("raw,expected", [(" 600 040 ", "600040"), ("PIN-600040", "600040"),
                                          ("12", None), ("", None), ("060004", None)])
def test_dirty_pincodes_normalise_instead_of_failing(raw, expected):
    assert api(full_name="Ravi K", pincode=raw).pincode == expected


def test_pincode_falls_back_to_the_address():
    assert api(full_name="Ravi K", pincode="??", address="12 MG Rd, Chennai - 600 040").pincode == "600040"


# ------------------------------------------- P2: dictionaries decoupled from generator
def test_production_code_does_not_import_the_generator():
    import pathlib
    import re

    from src import config
    pattern = re.compile(r"^\s*(from|import)\s+src\.data_generation", re.MULTILINE)
    for path in (pathlib.Path(config.ROOT) / "src").rglob("*.py"):
        if "data_generation" in path.parts:
            continue
        assert not pattern.search(path.read_text()), path


def test_dictionaries_cover_the_generators_noise():
    assert {h.lower() for h in vocab.HONORIFICS} - D.HONORIFICS <= {"sri"}
    assert {s.lower() for s in vocab.ADDRESS_ABBREVIATIONS.values()} <= set(D.ADDRESS_ABBREVIATIONS)
    assert {old.lower() for _, (_, _, old) in vocab.CITIES.items() if old} <= set(D.CITY_RENAMES)
    for canon, shorts in vocab.NICKNAMES.items():
        assert set(shorts) <= set(D.NICKNAMES.get(canon, [])), canon
    assert {m.lower() for m in vocab.MIDDLE_NAMES_MALE + vocab.MIDDLE_NAMES_FEMALE} <= D.OPTIONAL_NAME_TOKENS


def test_broader_address_and_city_tables():
    addr, _ = N.normalize_address("Flat 3, Sai Apts, Opp Govt Sch, Trichy")
    assert addr == "flat 3 sai apartments government school tiruchirappalli"


# --------------------------------------------------- P2: blocking passes and caps
def test_initial_surname_pass_links_abbreviated_surname(rec):
    a = rec("R0000001", name="Rahul B", dob=None, phone=None, pincode=None, insurance=None, address=None)
    b = rec("R0000002", name="Rahul Banerjee", dob=None, phone=None, pincode=None, insurance=None,
            address=None)
    c = rec("R0000003", name="Rahul Bose", dob=None, phone=None, pincode=None, insurance=None,
            address=None)
    pairs, _ = candidate_pairs({r.record_id: r for r in (a, b, c)}, passes=("init_surname",))
    got = set(zip(pairs["a"], pairs["b"], strict=True))
    assert ("R0000001", "R0000002") in got and ("R0000001", "R0000003") in got
    assert ("R0000002", "R0000003") not in got  # two full names never pair through this pass
    assert ("init_surname", f"f:b|{N.phonetic('rahul')}") in lookup_keys(a)  # looks up full names


def test_oversized_block_is_refined_not_dropped(rec):
    # 6 people share a name-pair key; cap 4 -> the block is too big, but the two records
    # in PIN region 600 form a small refined sub-block and are still compared.
    recs = {}
    for i, pin in enumerate(["600001", "600002", "110001", "110002", "400001", "500001"], start=1):
        recs[f"R{i:07d}"] = rec(f"R{i:07d}", name="Arun Kumar", dob=None, phone=None, insurance=None,
                                pincode=pin, address=None)
    pairs, stats = candidate_pairs(recs, caps={"name_pair": 4, "pin_phon": 4, "init_surname": 0},
                                   passes=("name_pair",))
    assert len(pairs) == 0 and stats["oversized_blocks"] == 1  # name_pair refines by birth year: none
    for r in recs.values():
        r.birth_year = 1990 if r.pincode.startswith("600") else None
    pairs, stats = candidate_pairs(recs, caps={"name_pair": 4}, passes=("name_pair",))
    assert list(zip(pairs["a"], pairs["b"], strict=True)) == [("R0000001", "R0000002")]
    assert stats["refined_sub_blocks"] == 1


def test_email_blocking_and_feature(rec):
    from src.features.similarity import pair_features
    a = rec("R0000001", name="Kavya Nair", phone=None, dob=None, insurance=None)
    b = rec("R0000002", name="K Nair", phone=None, dob=None, insurance=None, pincode=None)
    a.email = b.email = "kavya.nair@example.in"
    pairs, _ = candidate_pairs({"R0000001": a, "R0000002": b}, passes=("email",))
    assert len(pairs) == 1
    assert pair_features({"R0000001": a, "R0000002": b}, pairs)["email_exact"].iloc[0] == 1.0


def test_common_names_carry_less_weight(rec):
    from src.features.name_stats import NameStats
    from src.features.similarity import pair_features
    common = [rec(f"R{i:07d}", name="Ananya Mukherjee") for i in range(1, 40)]
    stats = NameStats.build(common + [rec("R0000099", name="Ilango Thirunavukkarasu")])
    pairs = pd.DataFrame({"a": ["R0000001", "R0000099"], "b": ["R0000002", "R0000098"]})
    recs = {r.record_id: r for r in common}
    recs["R0000099"] = rec("R0000099", name="Ilango Thirunavukkarasu")
    recs["R0000098"] = rec("R0000098", name="Ilango Thirunavukkarasu")
    f = pair_features(recs, pairs, stats)
    assert f["name_commonness"].iloc[0] > f["name_commonness"].iloc[1]
    assert f["shared_token_idf"].iloc[0] < f["shared_token_idf"].iloc[1]


# ----------------------------------------------------------- P2: B-cubed metric
def test_bcubed_matches_hand_computed_example():
    truth = pd.Series({"r1": "A", "r2": "A", "r3": "A", "r4": "B", "r5": "B"})
    pred = pd.Series({"r1": "x", "r2": "x", "r3": "y", "r4": "y", "r5": "y"})
    s = pairwise_scores(pred, truth)
    # precision per record: r1 1, r2 1, r3 1/3, r4 2/3, r5 2/3 -> 11/15
    # recall per record:    r1 2/3, r2 2/3, r3 1/3, r4 1, r5 1 -> 11/15
    assert s["bcubed_precision"] == pytest.approx(11 / 15)
    assert s["bcubed_recall"] == pytest.approx(11 / 15)
    assert s["entity_accuracy"] == 0.0  # neither true entity reproduced exactly


# --------------------------------------------------------- P1: review-queue bloat
def test_batch_queues_at_most_one_band_item_per_cluster(rec):
    recs = {f"R{i:07d}": rec(f"R{i:07d}", name=f"Name{i} Q", dob=None, insurance=None)
            for i in range(1, 5)}
    scored = pd.DataFrame({"a": ["R0000001", "R0000001", "R0000001"],
                           "b": ["R0000002", "R0000003", "R0000004"], "score": [0.5, 0.4, 0.3]})
    _, reviews = resolve(recs, scored, 0.75, 0.1)
    assert [(r.record_a, r.record_b) for r in reviews] == [("R0000001", "R0000002")]


def test_weak_gender_conflicts_are_not_queued(rec):
    a = rec("R0000001", gender="M")
    b = rec("R0000002", gender="F")
    scored = pd.DataFrame({"a": ["R0000001"], "b": ["R0000002"], "score": [0.80]})
    _, reviews = resolve({"R0000001": a, "R0000002": b}, scored, 0.75, 0.1)
    assert reviews == []
    scored["score"] = 0.95
    _, reviews = resolve({"R0000001": a, "R0000002": b}, scored, 0.75, 0.1)
    assert reviews and reviews[0].reason == "known genders differ"
