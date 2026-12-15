"""Normalise parsed records into comparable fields.

Principles: never overwrite the raw record; keep ambiguity instead of guessing
(an ambiguous day/month date keeps both readings); do not force names into a
first/last convention (Indian naming varies), keep the token list instead.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from dataclasses import dataclass, field

from src.adapters.base import ParsedRecord, parse_date_format
from src.normalization.dictionaries import (
    ADDRESS_ABBREVIATIONS,
    ADDRESS_FILLER,
    CITY_RENAMES,
    GENDER_MAP,
    HONORIFICS,
    NICKNAMES,
)

NON_ALPHA = re.compile(r"[^a-z ]+")
PIN_RE = re.compile(r"\b([1-9][0-9]{5})\b")
PIN_SPACED_RE = re.compile(r"\b([1-9][0-9]{2})\s([0-9]{3})\b")      # "600 040"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$")          # same rule as the DB CHECK
SPACES = re.compile(r"\s+")

# short form -> canonical names (a short form can stand for more than one name)
NICK_TO_CANON: dict[str, set[str]] = {}
for canon, shorts in NICKNAMES.items():
    for s in shorts:
        NICK_TO_CANON.setdefault(s, set()).add(canon)

_PHONETIC_RULES = [("ksh", "ks"), ("x", "ks"), ("ph", "f"), ("w", "v"), ("z", "j"), ("q", "k"),
                   ("ck", "k"), ("sh", "s"), ("th", "t"), ("dh", "d"), ("bh", "b"), ("kh", "k"),
                   ("gh", "g"), ("ch", "c"), ("ee", "i"), ("oo", "u"), ("y", "i")]


def phonetic(token: str) -> str:
    """Consonant-skeleton key tuned for Indian transliteration variants.

    Srinivas/Sreenivas -> srnvs, Lakshmi/Laxmi -> lksm, Sharma/Sarma -> srm,
    Mohammed/Muhammad -> mmd, Kumar/Kmar -> kmr.
    """
    s = token.lower()
    for a, b in _PHONETIC_RULES:
        s = s.replace(a, b)
    s = re.sub(r"(.)\1+", r"\1", s)
    if not s:
        return ""
    return (s[0] + re.sub(r"[aeiouh]", "", s[1:]))[:6]


@dataclass
class NormRecord:
    record_id: str
    source_system: str
    source_record_id: str
    record_date: dt.date | None
    name_tokens: list[str] = field(default_factory=list)   # all tokens, original order
    full_tokens: list[str] = field(default_factory=list)   # tokens with 2+ letters
    canon_tokens: list[str] = field(default_factory=list)  # full tokens + nickname canon forms
    initials: list[str] = field(default_factory=list)
    pkeys: list[str] = field(default_factory=list)          # phonetic keys of canon tokens
    full_name_norm: str | None = None
    dob: dt.date | None = None
    dob_alt: dt.date | None = None
    dob_is_placeholder: bool = False
    birth_year: int | None = None
    birth_year_approx: bool = False
    gender: str = "U"
    phone: str | None = None
    pincode: str | None = None
    address_norm: str | None = None
    insurance: str | None = None
    email: str | None = None
    raw: dict | None = field(default=None, repr=False, compare=False)  # original payload

    def to_db_row(self) -> dict:
        return {
            "record_id": self.record_id, "full_name_norm": self.full_name_norm,
            "name_tokens": self.name_tokens, "dob": self.dob, "dob_alt": self.dob_alt,
            "dob_is_placeholder": self.dob_is_placeholder, "birth_year": self.birth_year,
            "gender": self.gender, "phone": self.phone, "pincode": self.pincode,
            "address_norm": self.address_norm, "insurance_partial": self.insurance,
            "email": self.email,
        }


def normalize_name(name: str | None) -> list[str]:
    if not name:
        return []
    s = unicodedata.normalize("NFKC", name).lower().replace(".", " ").replace("'", "")
    s = NON_ALPHA.sub(" ", s)
    return [t for t in s.split() if t and t not in HONORIFICS]


def ascii_digits(text: str | None) -> str | None:
    """Map every Unicode decimal digit (Devanagari, Bengali, Tamil, fullwidth, ...) to 0-9.
    Python's \\d matches all of them, but the database CHECKs accept only ASCII digits, so a
    phone typed as '९८४५०१२३४५' used to pass normalisation and then fail the insert with 422."""
    if text is None:
        return None
    s = str(text)
    if s.isascii():
        return s
    return "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in s)


def normalize_phone(text: str | None) -> str | None:
    if not text:
        return None
    d = re.sub(r"[^0-9]", "", ascii_digits(text))
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    elif len(d) == 11 and d.startswith("0"):
        d = d[1:]
    return d if len(d) == 10 else None


def normalize_address(text: str | None) -> tuple[str | None, str | None]:
    """Returns (address_norm, pincode found inline)."""
    if not text:
        return None, None
    s = ascii_digits(unicodedata.normalize("NFKC", text).lower())
    s = PIN_SPACED_RE.sub(r"\1\2", s)
    m = PIN_RE.search(s)
    pin = m.group(1) if m else None
    s = PIN_RE.sub(" ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    words = " ".join(ADDRESS_ABBREVIATIONS.get(w, w) for w in s.split()).split()
    words = [CITY_RENAMES.get(w, w) for w in words if w not in ADDRESS_FILLER]
    out = SPACES.sub(" ", " ".join(words)).strip()
    return (out or None), pin


MIN_DOB = dt.date(1900, 1, 1)
MIN_BIRTH_YEAR = 1900


def today() -> dt.date:
    """The upper bound for dates of birth moves with the calendar (no hard-coded year)."""
    return dt.date.today()


def normalize_pincode(text: str | None) -> str | None:
    """'600 040', ' 600040 ', 'PIN-600040' -> '600040'; anything else -> None (never an error)."""
    if not text:
        return None
    digits = re.sub(r"[^0-9]", "", ascii_digits(str(text)))
    return digits if PIN_RE.fullmatch(digits) else None


def normalize_email(text: str | None) -> str | None:
    """Lower-cased email if it is well formed, else None. The raw value stays in raw_payload."""
    if not text:
        return None
    e = str(text).strip().lower()
    return e if EMAIL_RE.fullmatch(e) else None


def normalize_dob(text, formats, record_date: dt.date | None = None
                  ) -> tuple[dt.date | None, dt.date | None, bool]:
    """Impossible dates (before 1900, in the future, or after the record date) are
    treated as missing rather than trusted. The swapped day/month reading is kept only
    when the format that actually matched was numeric (a month name is unambiguous)."""
    d, fmt = parse_date_format(text, formats)
    latest = min(today(), record_date) if record_date else today()
    if d is None or not MIN_DOB <= d <= latest:
        return None, None, False
    alt = None
    numeric = "%b" not in fmt and "%B" not in fmt
    has_day_month = "%d" in fmt and "%m" in fmt
    if numeric and has_day_month and d.day <= 12 and d.day != d.month:
        try:
            alt = dt.date(d.year, d.day, d.month)
        except ValueError:
            alt = None
        if alt is not None and alt > latest:
            alt = None
    placeholder = d.day == 1 and d.month == 1
    return d, alt, placeholder


def name_fields(tokens: list[str]) -> dict:
    """Derived name fields from the normalised token list."""
    full = [t for t in tokens if len(t) >= 2]
    canon = list(full)
    for t in full:
        for c in sorted(NICK_TO_CANON.get(t, ())):
            if c not in canon:
                canon.append(c)
    return {"name_tokens": tokens, "full_tokens": full, "canon_tokens": canon,
            "initials": sorted({t[0] for t in tokens}),
            "pkeys": sorted({phonetic(t) for t in canon if phonetic(t)}),
            "full_name_norm": " ".join(tokens) or None}


def from_db(row: dict) -> NormRecord:
    """Rebuild a NormRecord from a normalized_records row joined with source_records."""
    dob = row.get("dob")
    return NormRecord(
        record_id=row["record_id"], source_system=row["source_system"],
        source_record_id=row["source_record_id"], record_date=row.get("record_date"),
        **name_fields(list(row.get("name_tokens") or [])),
        dob=dob, dob_alt=row.get("dob_alt"), dob_is_placeholder=bool(row.get("dob_is_placeholder")),
        birth_year=row.get("birth_year"), birth_year_approx=dob is None and row.get("birth_year") is not None,
        gender=row.get("gender") or "U", phone=row.get("phone"), pincode=row.get("pincode"),
        address_norm=row.get("address_norm"), insurance=row.get("insurance_partial"),
        email=row.get("email"))


def normalize(p: ParsedRecord) -> NormRecord:
    tokens = normalize_name(p.name)
    dob, alt, placeholder = normalize_dob(ascii_digits(p.dob_text), p.dob_formats, p.record_date)
    birth_year, approx = (dob.year, False) if dob else (None, False)
    if dob is None and p.age is not None and 0 <= p.age <= 120 and p.record_date is not None:
        # age-only record: the true birth year is this year or the one before
        birth_year, approx = p.record_date.year - p.age, True
        if not MIN_BIRTH_YEAR <= birth_year <= today().year:
            birth_year, approx = None, False
    address, inline_pin = normalize_address(p.address)
    pin = normalize_pincode(p.pincode) or inline_pin
    ins = re.sub(r"[^A-Z0-9]", "", ascii_digits(p.insurance or "").upper()) or None
    if ins is not None and not 3 <= len(ins) <= 10:
        ins = None
    return NormRecord(
        record_id=p.record_id, source_system=p.source_system,
        source_record_id=p.source_record_id, record_date=p.record_date,
        **name_fields(tokens),
        dob=dob, dob_alt=alt, dob_is_placeholder=placeholder,
        birth_year=birth_year, birth_year_approx=approx,
        gender=GENDER_MAP.get((p.gender or "").strip().lower().rstrip("."), "U"),
        phone=normalize_phone(p.phone), pincode=pin, address_norm=address,
        insurance=ins, email=normalize_email(p.extra.get("email")),
    )
