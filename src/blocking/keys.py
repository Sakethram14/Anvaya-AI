"""Blocking keys. Every record emits keys; two records become a candidate pair
when they share at least one key value.

Passes (key_type):
  phone         normalised 10-digit phone                         (B1)
  phon_year     phonetic code of EACH name token + birth year     (B2: spelling variants, swapped names)
  dob_init      date of birth (and swapped reading) + any initial (B3: initials, day/month swaps)
  ins           partial insurance number                           (B4)
  pin_phon      PIN code + phonetic code of each name token        (B6: no DOB/phone, e.g. pharmacy)
  name_pair     sorted phonetic codes of two name tokens           (B7: no DOB/phone/PIN overlap)
  init_surname  an initial + phonetic code of another name token   (B8: "rahul b" vs "rahul banerjee")
                Asymmetric: a record's written initial ("i:" role) is only paired with
                another record's full token starting with that letter ("f:" role), so two
                full names never pair through this pass.
  email         normalised email (fifth source)                    (B9)
The fuzzy-name pass (B5) uses the pg_trgm index and runs in the database path.

Block size. A key value shared by too many records carries little information and
would explode the number of pairs. Each pass has its own cap (PASS_CAPS). Instead of
dropping an oversized block outright, it is REFINED: only members that also share a
secondary attribute with each other (REFINE_BY: PIN region or birth year) are paired,
and only refined sub-blocks within the cap are kept. This keeps recall from decaying
as the database grows, which a single global cap does.
"""

from __future__ import annotations

from src.normalization.normalize import NormRecord, phonetic

KEY_TYPES = ("phone", "phon_year", "dob_init", "ins", "pin_phon", "name_pair", "init_surname",
             "email")

PASS_CAPS = {
    "phone": 25,          # a phone shared by more people is a shop or clinic number
    "phon_year": 100,
    "dob_init": 100,
    "ins": 50,
    "pin_phon": 100,
    "name_pair": 100,
    "init_surname": 30,   # recall +0.3pt on dev for +13% pairs; 100 would add +30% pairs
    "email": 10,
}

# Secondary attribute used to split an oversized block (None = drop the block).
REFINE_BY = {
    "phon_year": "pin3",
    "dob_init": "pin3",
    "ins": "birth_year",
    "pin_phon": "birth_year",
    "name_pair": "birth_year",
    "init_surname": "pin3",
}


def birth_years(r: NormRecord) -> list[int]:
    if r.birth_year is None:
        return []
    return [r.birth_year, r.birth_year - 1] if r.birth_year_approx else [r.birth_year]


def refine_value(r: NormRecord, how: str | None) -> str | None:
    if how == "pin3":
        return r.pincode[:3] if r.pincode else None
    if how == "birth_year":
        return str(r.birth_year) if r.birth_year is not None else None
    return None


ASYMMETRIC = {"init_surname"}


def lookup_keys(r: NormRecord) -> list[tuple[str, str]]:
    """Keys to search for when retrieving candidates for r: its own keys, except that an
    asymmetric pass looks up the opposite role ("i:" <-> "f:")."""
    out = []
    for k, v in blocking_keys(r):
        if k in ASYMMETRIC:
            v = ("f:" if v.startswith("i:") else "i:") + v[2:]
        out.append((k, v))
    return out


def lock_keys(r: NormRecord) -> list[str]:
    """Advisory-lock names for ingesting r. Any two records that can find each other through a
    key must share a lock, so the asymmetric pass locks on the key WITHOUT its role: "rahul b"
    (i:b|rl) and "rahul banerjee" (f:b|rl) both lock "init_surname\tb|rl"."""
    return sorted({f"{k}\t{v[2:] if k in ASYMMETRIC else v}" for k, v in blocking_keys(r)})


def blocking_keys(r: NormRecord) -> list[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()
    if r.phone:
        keys.add(("phone", r.phone))
    for pk in r.pkeys:
        for y in birth_years(r):
            keys.add(("phon_year", f"{pk}|{y}"))
        if r.pincode:
            keys.add(("pin_phon", f"{r.pincode}|{pk}"))
    for d in (r.dob, r.dob_alt):
        if d is not None:
            for i in r.initials:
                keys.add(("dob_init", f"{d.isoformat()}|{i}"))
    if r.insurance:
        keys.add(("ins", r.insurance))
    pk = r.pkeys
    for i in range(len(pk)):
        for j in range(i + 1, len(pk)):
            keys.add(("name_pair", f"{pk[i]}|{pk[j]}"))
    # initial of one token + sound of another: links "rahul b" to "rahul banerjee"
    singles = [t for t in r.name_tokens if len(t) == 1]
    for t in singles:
        for f in r.full_tokens:
            keys.add(("init_surname", f"i:{t}|{phonetic(f)}"))
    for a in r.full_tokens:
        for b in r.full_tokens:
            if a != b:
                keys.add(("init_surname", f"f:{a[0]}|{phonetic(b)}"))
    if r.email:
        keys.add(("email", r.email))
    return sorted(keys)
