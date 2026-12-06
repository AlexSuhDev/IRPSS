"""Сохраненные модели; при открытии интерфейса обучение не выполняется."""
import json

import joblib
import pandas as pd

from .dataset import FEATURES, dataset_hash
from .paths import MODELS

NODE_TYPES = ("РП-1", "ТП-1", "ТП-2")


def encode(rows):
    frame = pd.DataFrame(rows)
    result = frame.loc[:, list(FEATURES)].astype(float).copy()
    for name in NODE_TYPES[1:]:
        result[f"node_type_{name}"] = (frame["node_type"] == name).astype(float)
    return result


class Classifiers:
    def __init__(self):
        self.bundles = {}
        metrics_path = MODELS / "metrics.json"
        self.metrics = json.loads(metrics_path.read_text(encoding="utf-8")) if metrics_path.exists() else {}

    def predict(self, rows, kind="lightgbm"):
        if kind not in {"lightgbm", "random_forest"}:
            raise ValueError("Неизвестный классификатор")
        if kind not in self.bundles:
            path = MODELS / f"{kind}.joblib"
            if not path.exists():
                raise FileNotFoundError("Модель отсутствует. Выполните: python main.py train")
            bundle = joblib.load(path)
            if bundle["dataset_sha256"] != dataset_hash():
                raise ValueError("Датасет изменился после обучения. Повторите python main.py train")
            self.bundles[kind] = bundle
        bundle = self.bundles[kind]
        frame = encode(rows).loc[:, bundle["features"]]
        model = bundle["model"]
        labels = model.predict(frame)
        probabilities = model.predict_proba(frame)
        return [(str(label), float(max(p))) for label, p in zip(labels, probabilities)]
