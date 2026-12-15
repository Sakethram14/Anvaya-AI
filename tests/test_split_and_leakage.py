"""The sealed split is identity- and household-disjoint, reproducible, and the
pipeline never reads ground truth."""

import re
from pathlib import Path

import pandas as pd

from src import config
from src.data_generation.generator import Generator
from tests.conftest import requires_data

SRC = Path(config.ROOT) / "src"


def test_small_generation_is_deterministic_and_household_disjoint(tmp_path):
    a = Generator(seed=7, target_records=3000).run(tmp_path / "a")
    b = Generator(seed=7, target_records=3000).run(tmp_path / "b")
    assert a == b
    for sub in ("raw/hospital.csv", "splits/record_partition.csv", "truth/entity_truth.csv"):
        assert (tmp_path / "a" / sub).read_bytes() == (tmp_path / "b" / sub).read_bytes()
    t = pd.read_csv(tmp_path / "a" / "truth" / "entity_truth.csv")
    assert t.groupby("household_id")["partition"].nunique().max() == 1
    assert t.groupby("person_id")["partition"].nunique().max() == 1


def test_record_ids_do_not_reveal_identity(tmp_path):
    Generator(seed=7, target_records=3000).run(tmp_path)
    t = pd.read_csv(tmp_path / "truth" / "entity_truth.csv").sort_values("record_id")
    same_as_next = (t["person_id"].values[:-1] == t["person_id"].values[1:]).mean()
    assert same_as_next < 0.01  # records were shuffled before ids were assigned


@requires_data
def test_full_dataset_partitions_are_disjoint():
    t = pd.read_csv(config.TRUTH_DIR / "entity_truth.csv", dtype=str)
    assert t.groupby("household_id")["partition"].nunique().max() == 1
    sizes = t["partition"].value_counts(normalize=True)
    assert 0.15 < sizes["test"] < 0.25


def test_pipeline_code_never_reads_truth():
    offenders = []
    for path in SRC.rglob("*.py"):
        # evaluation may read truth; the generator writes it; config only names the folder
        if path.parts[-2] in ("evaluation", "data_generation") or path.name == "config.py":
            continue
        text = path.read_text()
        if re.search(r"TRUTH_DIR|entity_truth|dev_pairs|evaluation\.truth", text):
            offenders.append(str(path.relative_to(config.ROOT)))
    assert offenders == []


def test_test_labels_are_refused_without_explicit_permission():
    import pytest

    from src.evaluation import truth
    if not (config.TRUTH_DIR / "entity_truth.csv").exists():
        pytest.skip("no generated data")
    t = truth.load_truth()
    some_test = list(t.index[t["partition"] == "test"][:2])
    with pytest.raises(PermissionError):
        truth.person_of(some_test)
