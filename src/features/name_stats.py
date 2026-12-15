"""How common a name is, learned from a reference corpus (no labels involved).

The top source of false merges in v1 was two different people sharing a common name
("ananya mukherjee") with DOB and phone missing. Agreement on a rare name is strong
evidence; agreement on a common one is weak. NameStats stores document frequencies
of name tokens and of whole names (sorted tokens) over the reference partitions
(history + dev). Sealed partitions (test, holdout) are never counted.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from functools import lru_cache
from pathlib import Path

from src import config
from src.normalization.normalize import NormRecord

STATS_PATH = config.MODELS_DIR / "name_stats.json"


def name_key(r: NormRecord) -> str | None:
    return " ".join(sorted(r.full_tokens)) or None


class NameStats:
    def __init__(self, n_records: int, token_df: dict[str, int], name_df: dict[str, int]):
        self.n = max(1, n_records)
        self.token_df = token_df
        self.name_df = name_df

    @classmethod
    def build(cls, records) -> "NameStats":
        tok, names = Counter(), Counter()
        n = 0
        for r in records:
            n += 1
            tok.update(set(r.canon_tokens))
            k = name_key(r)
            if k:
                names[k] += 1
        # names seen once are implied (df defaults to 1) to keep the file small
        return cls(n, dict(tok), {k: v for k, v in names.items() if v >= 2})

    def idf(self, token: str) -> float:
        return math.log((self.n + 1) / (self.token_df.get(token, 0) + 1))

    def name_df_of(self, r: NormRecord) -> int:
        k = name_key(r)
        return self.name_df.get(k, 1) if k else 0

    def save(self, path: Path = STATS_PATH):
        path.write_text(json.dumps({"n_records": self.n, "token_df": dict(sorted(self.token_df.items())),
                                    "name_df": dict(sorted(self.name_df.items()))}) + "\n")

    @classmethod
    def load(cls, path: Path = STATS_PATH) -> "NameStats":
        d = json.loads(Path(path).read_text())
        return cls(d["n_records"], d["token_df"], d["name_df"])


@lru_cache(maxsize=1)
def default_stats() -> NameStats:
    if STATS_PATH.exists():
        return NameStats.load()
    return NameStats(1, {}, {})


def set_default(stats: NameStats) -> None:
    default_stats.cache_clear()
    stats.save()
