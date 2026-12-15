import datetime as dt

from src.adapters.base import get_adapter
from src.normalization.normalize import normalize, normalize_address, normalize_phone, phonetic


def test_each_source_date_format_parses():
    rows = {
        "hospital": {"dob": "1987-06-15", "visit_date": "2026-01-10"},
        "clinic": {"dob": "15/06/1987", "registered_on": "10/01/2026"},
        "lab": {"dob": "06-15-1987", "sample_date": "2026-01-10"},
        "pharmacy": {"dob": "15-06-1987", "bill_date": "2026-01-10"},
        "tpa": {"dob": "15-Jun-1987", "claim_date": "2026-01-10"},
    }
    for src, row in rows.items():
        rec = normalize(get_adapter(src).parse({"record_id": "R0000001", "source_record_id": "X", **row}))
        assert rec.dob == dt.date(1987, 6, 15), src


def test_ambiguous_day_month_keeps_both_readings(rec):
    r = rec(dob="05/08/1990", formats=("%d/%m/%Y",))
    assert r.dob == dt.date(1990, 8, 5)
    assert r.dob_alt == dt.date(1990, 5, 8)


def test_impossible_dob_treated_as_missing(rec):
    assert rec(dob="2027-06-02").dob is None                 # in the future
    assert rec(dob="1850-01-01").dob is None                 # before 1900
    assert rec(dob="2026-05-01", record_date=dt.date(2026, 1, 1)).dob is None  # after the visit


def test_placeholder_dob_flagged(rec):
    assert rec(dob="1975-01-01").dob_is_placeholder


def test_age_only_gives_approximate_birth_year(rec):
    r = rec(dob=None, age=40, record_date=dt.date(2026, 3, 1))
    assert r.birth_year == 1986 and r.birth_year_approx


def test_phone_formats():
    assert normalize_phone("+91 98450 12345") == "9845012345"
    assert normalize_phone("+91-98450-12345") == "9845012345"
    assert normalize_phone("098450 12345") == "9845012345"
    assert normalize_phone("12345") is None


def test_address_expands_abbreviations_renames_cities_and_extracts_pin():
    addr, pin = normalize_address("12, Gandhi Rd, Anna Ngr, Madras - 600040")
    assert addr == "12 gandhi road anna nagar chennai"
    assert pin == "600040"


def test_honorifics_stripped_and_initials_kept(rec):
    r = rec(name="Smt. R. Lakshmi")
    assert r.name_tokens == ["r", "lakshmi"]
    assert r.initials == ["l", "r"]


def test_phonetic_key_handles_indian_transliteration():
    assert phonetic("Srinivas") == phonetic("Sreenivas")
    assert phonetic("Lakshmi") == phonetic("Laxmi")
    assert phonetic("Sharma") == phonetic("Sarma")
    assert phonetic("Mohammed") == phonetic("Muhammad")


def test_nickname_adds_canonical_token(rec):
    assert "venkatesh" in rec(name="Venkat Rao").canon_tokens


def test_fifth_source_adapter_reorders_surname_first_names():
    row = {"record_id": "R0000009", "source_record_id": "TPA-1", "member_name": "REDDY, Srinivas K",
           "dob": "15-Jun-1987", "contact": "+91-98450-12345", "member_email": "s.reddy@example.in",
           "claim_date": "2026-07-01"}
    r = normalize(get_adapter("tpa").parse(row))
    assert r.name_tokens == ["srinivas", "k", "reddy"]
    assert r.phone == "9845012345" and r.email == "s.reddy@example.in"
