"""Central configuration. Every value can be overridden with an environment variable."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Minimal .env support: KEY=VALUE lines; real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")

DATA_DIR = Path(os.getenv("ANVAYA_DATA_DIR", ROOT / "data"))
RAW_DIR = DATA_DIR / "raw"
TRUTH_DIR = DATA_DIR / "truth"  # read ONLY by src/evaluation
SPLITS_DIR = DATA_DIR / "splits"
MANIFEST_PATH = DATA_DIR / "MANIFEST.sha256"

MODELS_DIR = ROOT / "models"
REPORTS_DIR = ROOT / "reports"
PREDICTIONS_DIR = ROOT / "predictions"

SEED = int(os.getenv("ANVAYA_SEED", "2026"))
TARGET_RECORDS = int(os.getenv("ANVAYA_TARGET_RECORDS", "200000"))

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://anvaya:anvaya@localhost:5432/anvaya"
)

MODEL_VERSION = os.getenv("MODEL_VERSION", "lgbm_v2")
NORMALIZATION_VERSION = "norm_v1"


SOURCES = ["hospital", "clinic", "lab", "pharmacy", "tpa"]
BASE_SOURCES = ["hospital", "clinic", "lab", "pharmacy"]
FIFTH_SOURCE = "tpa"
