"""Seeded synthetic patient-record generator.

Builds a population of fictional people grouped into households, then emits
records for five source systems in each system's own format, with realistic
noise. All randomness comes from one numpy Generator, so the same seed always
produces byte-identical files (checked against data/MANIFEST.sha256).

Outputs (all CSV, all gitignored except the manifest):
  raw/<source>.csv                 records in the source's own format
  splits/record_partition.csv      record_id, partition, is_late   (no identities)
  truth/entity_truth.csv           record_id -> person, household, noise tags
  truth/dev_pairs.csv              labelled pairs for the dev partition
"""

from __future__ import annotations

import datetime as dt
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from src.data_generation import vocab

START_DATE = dt.date(2021, 1, 1)
END_DATE = dt.date(2026, 10, 31)
FIFTH_START = dt.date(2026, 5, 1)
FIFTH_END = dt.date(2026, 11, 30)
REFERENCE_YEAR = 2026

SOURCE_WEIGHTS = {"hospital": 0.35, "clinic": 0.25, "lab": 0.225, "pharmacy": 0.175}
SOURCE_PREFIX = {"hospital": "HSP", "clinic": "CLN", "lab": "LAB", "pharmacy": "PHR", "tpa": "TPA"}

# Per-source rates of missing values / presence (realistic differences between systems)
DOB_MISSING = {"hospital": 0.05, "clinic": 0.10, "lab": 0.08, "pharmacy": 0.55, "tpa": 0.02}
PHONE_MISSING = {"hospital": 0.08, "clinic": 0.12, "lab": 0.15, "pharmacy": 0.20, "tpa": 0.05}
ADDRESS_MISSING = {"hospital": 0.03, "clinic": 0.08, "lab": 0.15, "pharmacy": 0.10, "tpa": 0.30}
PIN_MISSING = {"hospital": 0.05, "clinic": 0.15, "lab": 0.10, "pharmacy": 0.45, "tpa": 0.20}
INSURANCE_PRESENT = {"hospital": 0.80, "clinic": 0.40, "lab": 0.60, "pharmacy": 0.20, "tpa": 1.0}
GENDER_MISSING = {"hospital": 0.02, "clinic": 0.05, "lab": 0.05, "pharmacy": 0.40, "tpa": 0.05}

PARTITION_P = {"history": 0.70, "dev": 0.10, "test": 0.20}
DEV_TRAIN_SHARE = 0.75
LATE_SHARE = 0.10
# v2 holdout: carved out of the never-evaluated history partition by a hash of the
# household id (no RNG draw, so every v1 file stays byte-identical). Sealed before
# any v2 modelling because v2 was designed from v1's test-set error analysis.
HOLDOUT_SALT = "anvaya-holdout-v2"
HOLDOUT_SHARE = 0.28   # of history households -> about 40k records


@dataclass
class Address:
    house: str
    street: str
    area: str
    city: str
    pincode: str


@dataclass
class Person:
    person_id: str
    household_id: str
    region: str
    given: str
    middle: str
    family: str
    gender: str
    dob: dt.date
    phone: str
    old_phone: str | None
    phone_change: dt.date | None
    address: Address
    old_address: Address | None
    move_date: dt.date | None
    insurance: str | None
    email: str | None
    twin_of: str | None = None
    records: list = field(default_factory=list)


class Generator:
    def __init__(self, seed: int, target_records: int):
        self.rng = np.random.default_rng(seed)
        self.target = target_records
        self.people: list[Person] = []
        self.household_partition: dict[str, str] = {}
        self.household_devsplit: dict[str, str] = {}
        self._used_phones: set[str] = set()
        self._policy_counter = 0

    # ------------------------------------------------------------------ helpers
    def pick(self, items, p=None):
        if p is None:
            return items[int(self.rng.integers(len(items)))]
        return items[int(self.rng.choice(len(items), p=p))]

    def zipf_pick(self, items, s=0.9):
        w = 1.0 / np.arange(1, len(items) + 1) ** s
        return self.pick(items, w / w.sum())

    def chance(self, p: float) -> bool:
        return bool(self.rng.random() < p)

    def rand_date(self, start: dt.date, end: dt.date) -> dt.date:
        span = max(0, (end - start).days)
        return start + dt.timedelta(days=int(self.rng.integers(span + 1)))

    def new_phone(self) -> str:
        while True:
            p = str(int(self.rng.integers(6, 10))) + "".join(
                str(d) for d in self.rng.integers(0, 10, size=9))
            if p not in self._used_phones:
                self._used_phones.add(p)
                return p

    def new_address(self, region: str | None = None, city: str | None = None) -> Address:
        if city is None:
            cities = [c for c, (r, _, _) in vocab.CITIES.items() if region is None or r == region]
            city = self.pick(cities)
        prefix = vocab.CITIES[city][1]
        return Address(
            house=f"{int(self.rng.integers(1, 400))}" + (self.pick(["", "", "", "A", "B", "/2"])),
            street=self.pick(vocab.STREETS),
            area=self.pick(vocab.AREAS),
            city=city,
            pincode=prefix + f"{int(self.rng.integers(1, 100)):03d}",
        )

    # --------------------------------------------------------------- population
    def build_population(self):
        regions = list(vocab.REGIONS)
        rw = np.array([vocab.REGIONS[r][0] for r in regions])
        expected = 0
        h = 0
        while expected < self.target:
            h += 1
            hid = f"H{h:06d}"
            region = self.pick(regions, rw / rw.sum())
            members = self._household(hid, region)
            for m in members:
                n = int(min(self.rng.geometric(0.4), 10))
                m.records = [None] * n
                expected += n
            self.people.extend(members)
            u = self.rng.random()
            part = "history" if u < PARTITION_P["history"] else (
                "dev" if u < PARTITION_P["history"] + PARTITION_P["dev"] else "test")
            if part == "dev":
                part = "dev_train" if self.chance(DEV_TRAIN_SHARE) else "dev_val"
            self.household_partition[hid] = part

    def _household(self, hid: str, region: str) -> list[Person]:
        _, males, females, families, patronymic = vocab.REGIONS[region]
        city_region = region if self.chance(0.9) else None  # some families migrate
        home = self.new_address(city_region)
        moved = self.chance(0.25)
        old_home = self.new_address(region if self.chance(0.6) else None) if moved else None
        move_date = self.rand_date(dt.date(2022, 1, 1), dt.date(2026, 6, 30)) if moved else None
        size = int(self.pick([1, 2, 3, 4, 5], [0.33, 0.25, 0.20, 0.15, 0.07]))
        household_phone = self.new_phone()
        family_policy = self._new_policy() if self.chance(0.6) else None
        family_name = self.zipf_pick(families)
        initial_style = patronymic and self.chance(0.5)

        head_gender = "M" if self.chance(0.6) else "F"
        head_age = int(self.rng.integers(25, 76))
        specs = [("head", head_gender, head_age)]
        if size >= 2:
            if self.chance(0.85):
                specs.append(("spouse", "F" if head_gender == "M" else "M",
                              max(20, head_age + int(self.rng.integers(-8, 9)))))
            n_children = size - len(specs)
            child_ages = [max(0, head_age - int(self.rng.integers(20, 36))) for _ in range(n_children)]
            twins = n_children >= 2 and self.chance(0.20)
            if twins:
                child_ages[1] = child_ages[0]
            for i, a in enumerate(child_ages):
                specs.append(("child_twin" if twins and i < 2 else "child",
                              "M" if self.chance(0.5) else "F", a))

        members: list[Person] = []
        head_given = None
        twin_dob = None
        for idx, (role, gender, age) in enumerate(specs):
            if self.chance(0.003):
                gender = "O"
            names = males if gender in ("M", "O") else females
            given = self.zipf_pick(names, 0.7)
            while any(given == m.given for m in members):
                given = self.zipf_pick(names, 0.7)
            if role == "head":
                head_given = given
            mids = vocab.MIDDLE_NAMES_MALE if gender == "M" else vocab.MIDDLE_NAMES_FEMALE
            middle = self.pick(mids) if self.chance(0.25) else ""
            if initial_style:
                fam = self.pick(males) if role == "head" else head_given
            else:
                fam = family_name
            birth_year = REFERENCE_YEAR - age
            dob = dt.date(birth_year, 1, 1) + dt.timedelta(days=int(self.rng.integers(0, 365)))
            if dob > END_DATE:  # nobody is born after the last record date
                dob = END_DATE - dt.timedelta(days=int(self.rng.integers(30, 300)))
            if role == "child_twin":
                if twin_dob is None:
                    twin_dob = dob
                else:
                    dob = twin_dob
            adult = age >= 18
            phone = self.new_phone() if adult and self.chance(0.85) else household_phone
            has_old_phone = adult and self.chance(0.25)
            insured = family_policy is not None or self.chance(0.55)
            if family_policy is not None:
                insurance = f"{family_policy}{idx + 1:02d}"
            elif insured:
                insurance = f"{self._new_policy()}01"
            else:
                insurance = None
            pid = f"P{len(self.people) + len(members) + 1:06d}"
            email = (f"{given.lower()}.{fam.lower()}{int(self.rng.integers(1, 100))}@example.in"
                     if adult and self.chance(0.7) else None)
            members.append(Person(
                person_id=pid, household_id=hid, region=region, given=given, middle=middle,
                family=fam, gender=gender, dob=dob, phone=phone,
                old_phone=self.new_phone() if has_old_phone else None,
                phone_change=self.rand_date(dt.date(2022, 1, 1), dt.date(2026, 6, 30))
                if has_old_phone else None,
                address=home, old_address=old_home, move_date=move_date,
                insurance=insurance, email=email,
            ))
        twins = [m for m, s in zip(members, specs, strict=True) if s[0] == "child_twin"]
        if len(twins) == 2:
            twins[0].twin_of, twins[1].twin_of = twins[1].person_id, twins[0].person_id
        return members

    def _new_policy(self) -> str:
        self._policy_counter += 1
        return f"{int(self.rng.integers(0, 10000)):04d}"

    # ----------------------------------------------------------------- records
    def build_records(self) -> list[dict]:
        rows = []
        sources = list(SOURCE_WEIGHTS)
        sw = np.array(list(SOURCE_WEIGHTS.values()))
        for person in self.people:
            earliest = min(max(START_DATE, person.dob), END_DATE)
            for _ in person.records:
                src = self.pick(sources, sw / sw.sum())
                rdate = self.rand_date(earliest, END_DATE)
                rows.append(self._emit(person, src, rdate))
            if person.insurance and self.chance(0.14):
                rdate = self.rand_date(min(max(FIFTH_START, person.dob), FIFTH_END), FIFTH_END)
                rows.append(self._emit(person, "tpa", rdate))
        return rows

    def _observed(self, p: Person, rdate: dt.date) -> dict:
        addr = p.address
        if p.old_address is not None and p.move_date and rdate < p.move_date:
            addr = p.old_address
        phone = p.phone
        if p.old_phone and p.phone_change and rdate < p.phone_change:
            phone = p.old_phone
        return {"given": p.given, "middle": p.middle, "family": p.family, "gender": p.gender,
                "dob": p.dob, "phone": phone, "addr": addr, "insurance": p.insurance,
                "email": p.email, "tags": []}

    def _name_noise(self, o: dict):
        tags = o["tags"]
        if o["middle"] and self.chance(0.5):
            o["middle"] = ""
        if self.chance(0.08):
            canon = o["given"].lower()
            if canon in vocab.NICKNAMES:
                o["given"] = self.pick(vocab.NICKNAMES[canon]).title()
                tags.append("nickname")
        if self.chance(0.12):
            key = self.pick(["given", "family"])
            new = self._transliterate(o[key])
            if new != o[key]:
                o[key] = new
                tags.append("translit")
        if self.chance(0.08):
            key = self.pick(["given", "family"])
            tok = o[key]
            if len(tok) > 4:
                i = int(self.rng.integers(1, len(tok) - 1))
                o[key] = tok[:i] + tok[i + 1:]
                tags.append("char_del")
        if self.chance(0.15):
            key = self.pick(["given", "family"])
            o[key] = o[key][0]
            tags.append("initials")
        if self.chance(0.10):
            o["given"], o["family"] = o["family"], o["given"]
            tags.append("swap_name")

    def _transliterate(self, token: str) -> str:
        low = token.lower()
        options = [(a, b) for a, b in vocab.TRANSLITERATIONS if a in low]
        if not options:
            return token
        a, b = options[int(self.rng.integers(len(options)))]
        idx = low.find(a)
        out = low[:idx] + b + low[idx + len(a):]
        return out.title()

    def _dob_noise(self, o: dict, src: str):
        tags = o["tags"]
        o["age"] = None
        if self.chance(DOB_MISSING[src]):
            if src == "pharmacy" and self.chance(0.7):
                tags.append("age_only")
                o["age_ref"] = True
            else:
                tags.append("dob_missing")
            o["dob"] = None
            return
        d = o["dob"]
        if self.chance(0.04):
            o["dob"] = dt.date(d.year, 1, 1)
            if o["dob"] != d:
                tags.append("dob_placeholder")
            return
        if self.chance(0.05) and d.day <= 12 and d.day != d.month:
            o["dob"] = dt.date(d.year, d.day, d.month)
            tags.append("dob_swap")
            return
        if self.chance(0.02):
            if self.chance(0.5):
                o["dob"] = d + dt.timedelta(days=int(self.pick([-3, -2, -1, 1, 2, 3])))
            else:
                try:
                    o["dob"] = d.replace(year=d.year + int(self.pick([-1, 1])))
                except ValueError:
                    o["dob"] = d + dt.timedelta(days=365)
            tags.append("dob_typo")

    def _contact_noise(self, o: dict, src: str):
        tags = o["tags"]
        if self.chance(PHONE_MISSING[src]):
            o["phone"] = None
            tags.append("phone_missing")
        elif self.chance(0.02):
            ph = list(o["phone"])
            i = int(self.rng.integers(1, 10))
            ph[i] = str((int(ph[i]) + int(self.rng.integers(1, 9))) % 10)
            o["phone"] = "".join(ph)
            tags.append("phone_typo")
        if o["insurance"] is not None:
            if not self.chance(INSURANCE_PRESENT[src]):
                o["insurance"] = None
            elif self.chance(0.05):
                s = list(o["insurance"])
                i = int(self.rng.integers(0, len(s) - 1))
                s[i], s[i + 1] = s[i + 1], s[i]
                if "".join(s) == o["insurance"]:
                    s[i] = str((int(s[i]) + 1) % 10)
                o["insurance"] = "".join(s)
                tags.append("ins_typo")
        if self.chance(GENDER_MISSING[src]):
            o["gender"] = None
            tags.append("gender_missing")

    def _address_text(self, a: Address, o: dict, src: str) -> tuple[str | None, str | None]:
        tags = o["tags"]
        if self.chance(ADDRESS_MISSING[src]):
            tags.append("address_missing")
            text = None
        else:
            city = a.city
            old = vocab.CITIES[a.city][2]
            if old and self.chance(0.30):
                city = old
                tags.append("city_old_name")
            if src == "pharmacy":
                text = f"near {self.pick(vocab.LANDMARKS)}, {a.area}, {city}"
            elif src == "tpa":
                text = f"{a.area}, {city}"
            else:
                text = f"{a.house}, {a.street}, {a.area}, {city}"
            if self.chance(0.20):
                for full, short in vocab.ADDRESS_ABBREVIATIONS.items():
                    text = text.replace(full, short)
                tags.append("addr_abbrev")
        pin = None if self.chance(PIN_MISSING[src]) else a.pincode
        if pin is None:
            tags.append("pin_missing")
        return text, pin

    def _emit(self, p: Person, src: str, rdate: dt.date) -> dict:
        o = self._observed(p, rdate)
        if p.old_address is not None and o["addr"] is p.old_address:
            o["tags"].append("old_address")
        if p.old_phone and o["phone"] == p.old_phone:
            o["tags"].append("old_phone")
        self._name_noise(o)
        self._dob_noise(o, src)
        self._contact_noise(o, src)
        addr_text, pin = self._address_text(o["addr"], o, src)
        age = None
        if o.get("age_ref"):
            age = rdate.year - p.dob.year - ((rdate.month, rdate.day) < (p.dob.month, p.dob.day))
        row = {"_person": p.person_id, "_household": p.household_id, "_source": src,
               "_tags": "|".join(o["tags"]), "_date": rdate}
        row.update(self._format(src, o, addr_text, pin, age, rdate))
        return row

    def _format(self, src, o, addr_text, pin, age, rdate) -> dict:
        given, middle, family = o["given"], o["middle"], o["family"]
        g = o["gender"]
        ph = o["phone"]
        ins = o["insurance"]
        dob = o["dob"]
        honor = ""
        if src in ("clinic", "pharmacy") and self.chance(0.10):
            honor = self.pick(["Mr", "Shri", "Dr"]) if g == "M" else self.pick(["Mrs", "Smt", "Ms"])
            honor += ". " if self.chance(0.5) else " "

        def join(*parts):
            return " ".join(x for x in parts if x)

        if src == "hospital":
            return {"first_name": given, "middle_name": middle, "last_name": family,
                    "dob": dob.isoformat() if dob else "",
                    "gender": g or "", "phone": ph or "",
                    "address_line": addr_text.rsplit(", ", 1)[0] if addr_text else "",
                    "city": addr_text.rsplit(", ", 1)[1] if addr_text else "",
                    "pincode": pin or "", "insurance_no": ins or "",
                    "visit_date": rdate.isoformat()}
        if src == "clinic":
            full = honor + join(given, middle, family)
            addr = addr_text or ""
            if pin:
                addr = f"{addr} - {pin}" if addr else pin
            return {"full_name": full, "dob": dob.strftime("%d/%m/%Y") if dob else "",
                    "sex": {"M": "Male", "F": "Female", "O": "Other"}.get(g, ""),
                    "mobile": f"{ph[:5]} {ph[5:]}" if ph else "", "address": addr,
                    "insurance": ins or "", "registered_on": rdate.strftime("%d/%m/%Y")}
        if src == "lab":
            if len(family) > 1 and len(given) > 1 and self.chance(0.6):
                name = f"{family[0]}. {join(given, middle)}"
            else:
                name = join(given, middle, family)
            return {"patient_name": name, "dob": dob.strftime("%m-%d-%Y") if dob else "",
                    "gender": g if g in ("M", "F") else "",
                    "contact": f"+91 {ph}" if ph else "", "address": addr_text or "",
                    "pin": pin or "", "policy_ref": ins or "", "sample_date": rdate.isoformat()}
        if src == "pharmacy":
            name = honor + join(given, family)
            if self.chance(0.5):
                name = name.upper()
            phone = ""
            if ph:
                phone = ph if self.chance(0.6) else f"+91-{ph[:5]}-{ph[5:]}"
            return {"customer_name": name, "age": "" if age is None else str(age),
                    "dob": dob.strftime("%d-%m-%Y") if dob else "",
                    "gender": g if g in ("M", "F") else "", "mobile": phone,
                    "locality": addr_text or "", "pincode": pin or "",
                    "insurance": ins or "", "bill_date": rdate.isoformat()}
        # tpa: the fifth source (different format + an extra field: member_email)
        mid_init = middle[0] if middle else ""
        name = f"{family.upper()}, {join(given, mid_init)}"
        return {"member_name": name, "dob": dob.strftime("%d-%b-%Y") if dob else "",
                "gender": g if g in ("M", "F") else "",
                "contact": f"+91-{ph[:5]}-{ph[5:]}" if ph else "",
                "address": addr_text or "", "pin": pin or "", "policy_suffix": ins or "",
                "member_email": (o["email"] or "") if self.chance(0.85) else "",
                "claim_date": rdate.isoformat()}

    # ------------------------------------------------------------------ output
    def run(self, out_dir: Path) -> dict:
        self.build_population()
        rows = self.build_records()
        order = self.rng.permutation(len(rows))  # shuffle so IDs leak nothing about identity
        rows = [rows[i] for i in order]
        counters = {s: 0 for s in SOURCE_PREFIX}
        for i, r in enumerate(rows, start=1):
            r["record_id"] = f"R{i:07d}"
            counters[r["_source"]] += 1
            r["source_record_id"] = f"{SOURCE_PREFIX[r['_source']]}-{counters[r['_source']]:06d}"

        raw_dir, truth_dir, split_dir = out_dir / "raw", out_dir / "truth", out_dir / "splits"
        for d in (raw_dir, truth_dir, split_dir):
            d.mkdir(parents=True, exist_ok=True)

        for src in SOURCE_PREFIX:
            sub = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows
                   if r["_source"] == src]
            df = pd.DataFrame(sub)
            cols = ["record_id", "source_record_id"] + [c for c in df.columns
                                                         if c not in ("record_id", "source_record_id")]
            write_csv(df[cols], raw_dir / f"{src}.csv")

        meta = pd.DataFrame({
            "record_id": [r["record_id"] for r in rows],
            "person_id": [r["_person"] for r in rows],
            "household_id": [r["_household"] for r in rows],
            "source_system": [r["_source"] for r in rows],
            "record_date": [r["_date"].isoformat() for r in rows],
            "noise_tags": [r["_tags"] for r in rows],
        })
        meta["partition"] = meta["household_id"].map(self.household_partition)
        meta["is_late"] = 0
        meta["group"] = meta["partition"].str.replace("_train", "").str.replace("_val", "")
        for grp in ("dev", "test"):
            idx = meta.index[meta["group"] == grp]
            sub = meta.loc[idx].sort_values(["record_date", "record_id"], ascending=[False, False])
            n_late = int(round(len(sub) * LATE_SHARE))
            meta.loc[sub.index[:n_late], "is_late"] = 1
        meta = meta.sort_values("record_id").reset_index(drop=True)

        write_csv(meta[["record_id", "partition", "is_late"]], split_dir / "record_partition.csv")
        write_csv(meta[["record_id", "person_id", "household_id", "source_system", "partition",
                        "noise_tags"]], truth_dir / "entity_truth.csv")
        write_csv(self._dev_pairs(meta), truth_dir / "dev_pairs.csv")
        write_csv(holdout_split(meta), split_dir / "holdout_v2.csv")
        return {
            "people": len(self.people), "households": len(self.household_partition),
            "records": len(rows),
            "by_partition": meta["partition"].value_counts().sort_index().to_dict(),
            "by_source": meta["source_system"].value_counts().sort_index().to_dict(),
        }

    def _dev_pairs(self, meta: pd.DataFrame) -> pd.DataFrame:
        dev = meta[meta["group"] == "dev"][["record_id", "person_id", "household_id"]]
        twin_of = {p.person_id: p.twin_of for p in self.people if p.twin_of}
        out = []
        for _, grp in dev.groupby("household_id", sort=True):
            recs = grp.sort_values("record_id").to_records(index=False)
            for i in range(len(recs)):
                for j in range(i + 1, len(recs)):
                    a, b = recs[i], recs[j]
                    if a.person_id == b.person_id:
                        kind, label = "true_match", 1
                    elif twin_of.get(a.person_id) == b.person_id:
                        kind, label = "twin", 0
                    else:
                        kind, label = "same_household", 0
                    out.append((a.record_id, b.record_id, label, kind))
        return pd.DataFrame(out, columns=["record_a", "record_b", "label", "pair_type"])


def in_holdout(household_id: str) -> bool:
    digest = hashlib.sha256(f"{HOLDOUT_SALT}:{household_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64 < HOLDOUT_SHARE


def holdout_split(meta: pd.DataFrame) -> pd.DataFrame:
    """record_id, is_late for the v2 holdout (whole households from history; newest 10% late)."""
    h = meta[(meta["partition"] == "history") & meta["household_id"].map(in_holdout)].copy()
    h = h.sort_values(["record_date", "record_id"], ascending=[False, False])
    h["is_late"] = 0
    h.loc[h.index[:int(round(len(h) * LATE_SHARE))], "is_late"] = 1
    return h.sort_values("record_id")[["record_id", "is_late"]]


def write_csv(df: pd.DataFrame, path: Path):
    df.to_csv(path, index=False, lineterminator="\n")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest_lines(data_dir: Path) -> list[str]:
    files = sorted(p for sub in ("raw", "splits", "truth") for p in (data_dir / sub).glob("*.csv"))
    return [f"{sha256(p)}  {p.relative_to(data_dir).as_posix()}" for p in files]
