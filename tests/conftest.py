from __future__ import annotations

import datetime as dt

import pytest

from src import config
from src.adapters.base import ParsedRecord
from src.normalization.normalize import NormRecord, normalize


def make(record_id="R0000001", name="Srinivas Kumar Reddy", dob="1987-06-15", phone="9845012345",
         address="12, Gandhi Road, Anna Nagar, Chennai", pincode="600040", insurance="019301",
         gender="M", source="hospital", age=None, record_date=dt.date(2026, 1, 10),
         formats=("%Y-%m-%d",)) -> NormRecord:
    """Build a normalised record the way the pipeline would."""
    return normalize(ParsedRecord(
        record_id=record_id, source_system=source, source_record_id=f"SRC-{record_id}",
        record_date=record_date, name=name, dob_text=dob, dob_formats=formats, age=age,
        gender=gender, phone=phone, address=address, pincode=pincode, insurance=insurance))


@pytest.fixture
def rec():
    return make


def data_available() -> bool:
    return (config.SPLITS_DIR / "record_partition.csv").exists() and \
        (config.TRUTH_DIR / "entity_truth.csv").exists()


def db_available() -> bool:
    try:
        import psycopg
        with psycopg.connect(config.DATABASE_URL, connect_timeout=2) as conn:
            conn.execute("SELECT 1 FROM source_systems LIMIT 1")
        return True
    except Exception:  # noqa: BLE001
        return False


requires_data = pytest.mark.skipif(not data_available(), reason="run python -m scripts.generate_data")
requires_db = pytest.mark.skipif(not db_available(), reason="no PostgreSQL at DATABASE_URL")
