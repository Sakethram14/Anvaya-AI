"""LightGBM pairwise matcher: training, persistence and scoring."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from src import config
from src.features.similarity import FEATURES

PARAMS = {
    "objective": "binary",
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_data_in_leaf": 40,
    "feature_fraction": 0.9,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 1.0,
    "seed": 2026,
    "deterministic": True,
    "force_row_wise": True,
    "num_threads": 2,
    "verbose": -1,
}


def train(f_train: pd.DataFrame, y_train, f_val: pd.DataFrame, y_val,
          rounds: int = 600) -> lgb.Booster:
    dtrain = lgb.Dataset(f_train[FEATURES], label=np.asarray(y_train), free_raw_data=False)
    dval = lgb.Dataset(f_val[FEATURES], label=np.asarray(y_val), reference=dtrain)
    return lgb.train(PARAMS, dtrain, num_boost_round=rounds, valid_sets=[dval],
                     callbacks=[lgb.early_stopping(50, verbose=False)])


@dataclass
class Scorer:
    booster: lgb.Booster
    t_merge: float = 0.5
    t_review: float = 0.3
    version: str = config.MODEL_VERSION
    meta: dict = field(default_factory=dict)

    def score(self, features: pd.DataFrame) -> np.ndarray:
        if len(features) == 0:
            return np.zeros(0)
        return self.booster.predict(features[FEATURES], num_iteration=self.booster.best_iteration)

    def save(self, directory: Path = config.MODELS_DIR):
        directory.mkdir(parents=True, exist_ok=True)
        self.booster.save_model(str(directory / f"{self.version}.txt"),
                                num_iteration=self.booster.best_iteration)
        meta = {**self.meta, "version": self.version, "features": FEATURES,
                "t_merge": self.t_merge, "t_review": self.t_review}
        (directory / f"{self.version}.json").write_text(json.dumps(meta, indent=2) + "\n")

    @classmethod
    def load(cls, directory: Path = config.MODELS_DIR, version: str = config.MODEL_VERSION):
        meta = json.loads((directory / f"{version}.json").read_text())
        if meta["features"] != FEATURES:
            raise ValueError("model was trained on a different feature list; retrain it")
        booster = lgb.Booster(model_file=str(directory / f"{version}.txt"))
        return cls(booster=booster, t_merge=meta["t_merge"], t_review=meta["t_review"],
                   version=version, meta=meta)
