"""Source adapters: map each source system's own format onto one parsed shape.

Adding a source means adding one adapter class and registering it; blocking,
features and grouping do not change.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from src.normalization.dictionaries import SOURCE_DOB_FORMATS

DIGITS = re.compile(r"\D+")


@dataclass
class ParsedRecord:
    record_id: str
    source_system: str
    source_record_id: str
    record_date: dt.date | None
    name: str | None                  # full name in the order the source wrote it
    dob_text: str | None
    dob_formats: tuple[str, ...]      # strptime formats to try, in order
    age: int | None
    gender: str | None
    phone: str | None
    address: str | None
    pincode: str | None
    insurance: str | None
    extra: dict = field(default_factory=dict)


def clean(value) -> str | None:
    """Empty strings, NaN and whitespace become None."""
    if value is None:
        return None
    if isinstance(value, float) and value != value:  # NaN
        return None
    s = str(value).strip()
    return s or None


def parse_date_format(text: str | None, formats: tuple[str, ...]) -> tuple[dt.date | None, str | None]:
    """Returns (date, the format that matched) -- callers need the matched format to know
    whether the date was numeric and therefore possibly day/month ambiguous."""
    if not text:
        return None, None
    for fmt in formats:
        try:
            return dt.datetime.strptime(text, fmt).date(), fmt
        except ValueError:
            continue
    return None, None


def parse_date(text: str | None, formats: tuple[str, ...]) -> dt.date | None:
    return parse_date_format(text, formats)[0]


class SourceAdapter:
    source_system: str = ""

    def parse(self, row: dict) -> ParsedRecord:  # pragma: no cover - interface
        raise NotImplementedError


class HospitalAdapter(SourceAdapter):
    source_system = "hospital"

    def parse(self, row):
        name = " ".join(x for x in (clean(row.get("first_name")), clean(row.get("middle_name")),
                                    clean(row.get("last_name"))) if x) or None
        addr = ", ".join(x for x in (clean(row.get("address_line")), clean(row.get("city"))) if x)
        return ParsedRecord(
            record_id=row["record_id"], source_system=self.source_system,
            source_record_id=row["source_record_id"],
            record_date=parse_date(clean(row.get("visit_date")), ("%Y-%m-%d",)),
            name=name, dob_text=clean(row.get("dob")), dob_formats=("%Y-%m-%d",), age=None,
            gender=clean(row.get("gender")), phone=clean(row.get("phone")), address=addr or None,
            pincode=clean(row.get("pincode")), insurance=clean(row.get("insurance_no")))


class ClinicAdapter(SourceAdapter):
    source_system = "clinic"

    def parse(self, row):
        return ParsedRecord(
            record_id=row["record_id"], source_system=self.source_system,
            source_record_id=row["source_record_id"],
            record_date=parse_date(clean(row.get("registered_on")), ("%d/%m/%Y",)),
            name=clean(row.get("full_name")), dob_text=clean(row.get("dob")),
            dob_formats=("%d/%m/%Y",), age=None, gender=clean(row.get("sex")),
            phone=clean(row.get("mobile")), address=clean(row.get("address")),
            pincode=None,  # written inline in the address; the normaliser extracts it
            insurance=clean(row.get("insurance")))


class LabAdapter(SourceAdapter):
    source_system = "lab"

    def parse(self, row):
        return ParsedRecord(
            record_id=row["record_id"], source_system=self.source_system,
            source_record_id=row["source_record_id"],
            record_date=parse_date(clean(row.get("sample_date")), ("%Y-%m-%d",)),
            name=clean(row.get("patient_name")), dob_text=clean(row.get("dob")),
            dob_formats=("%m-%d-%Y",), age=None, gender=clean(row.get("gender")),
            phone=clean(row.get("contact")), address=clean(row.get("address")),
            pincode=clean(row.get("pin")), insurance=clean(row.get("policy_ref")))


class PharmacyAdapter(SourceAdapter):
    source_system = "pharmacy"

    def parse(self, row):
        age = clean(row.get("age"))
        return ParsedRecord(
            record_id=row["record_id"], source_system=self.source_system,
            source_record_id=row["source_record_id"],
            record_date=parse_date(clean(row.get("bill_date")), ("%Y-%m-%d",)),
            name=clean(row.get("customer_name")), dob_text=clean(row.get("dob")),
            dob_formats=("%d-%m-%Y",), age=int(float(age)) if age else None,
            gender=clean(row.get("gender")), phone=clean(row.get("mobile")),
            address=clean(row.get("locality")), pincode=clean(row.get("pincode")),
            insurance=clean(row.get("insurance")))


class TpaAdapter(SourceAdapter):
    """Fifth source (insurance TPA claims desk): 'SURNAME, Given M' names,
    DD-Mon-YYYY dates and one extra field, member_email."""

    source_system = "tpa"

    def parse(self, row):
        name = clean(row.get("member_name"))
        if name and "," in name:
            family, given = (p.strip() for p in name.split(",", 1))
            name = f"{given} {family}".strip()
        return ParsedRecord(
            record_id=row["record_id"], source_system=self.source_system,
            source_record_id=row["source_record_id"],
            record_date=parse_date(clean(row.get("claim_date")), ("%Y-%m-%d",)),
            name=name, dob_text=clean(row.get("dob")), dob_formats=("%d-%b-%Y",), age=None,
            gender=clean(row.get("gender")), phone=clean(row.get("contact")),
            address=clean(row.get("address")), pincode=clean(row.get("pin")),
            insurance=clean(row.get("policy_suffix")),
            extra={"email": clean(row.get("member_email"))})


class ApiAdapter(SourceAdapter):
    """Canonical JSON shape accepted by the REST API (any source system).

    Dates of birth may arrive in any supported format. When the record is sent on behalf
    of a known source, that source's own format is tried first (a lab's "06-05-1990" is
    month-first, a pharmacy's is day-first); the swapped reading is kept as dob_alt either way.
    A missing record_date means the record arrives now.
    """

    source_system = "api"
    DOB_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m-%d-%Y", "%m/%d/%Y", "%d-%b-%Y",
                   "%d %b %Y", "%d.%m.%Y")

    @classmethod
    def formats_for(cls, source_system: str) -> tuple[str, ...]:
        hint = SOURCE_DOB_FORMATS.get(source_system)
        return ((hint,) if hint else ()) + tuple(f for f in cls.DOB_FORMATS if f != hint)

    def parse(self, row):
        rd = clean(row.get("record_date"))
        age = row.get("age")
        return ParsedRecord(
            record_id=row["record_id"], source_system=row["source_system"],
            source_record_id=row["source_record_id"],
            record_date=(parse_date(rd, ("%Y-%m-%d",)) if rd else None) or dt.date.today(),
            name=clean(row.get("full_name")), dob_text=clean(row.get("date_of_birth")),
            dob_formats=self.formats_for(row["source_system"]),
            age=int(age) if age is not None else None,
            gender=clean(row.get("gender")), phone=clean(row.get("phone")),
            address=clean(row.get("address")), pincode=clean(row.get("pincode")),
            insurance=clean(row.get("insurance_partial")),
            extra={"email": clean(row.get("email"))})


ADAPTERS: dict[str, SourceAdapter] = {
    a.source_system: a for a in (HospitalAdapter(), ClinicAdapter(), LabAdapter(),
                                 PharmacyAdapter(), TpaAdapter())
}


def get_adapter(source_system: str) -> SourceAdapter:
    try:
        return ADAPTERS[source_system]
    except KeyError:
        raise ValueError(f"no adapter registered for source '{source_system}'") from None
