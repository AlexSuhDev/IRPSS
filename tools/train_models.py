"""Воспроизводимое обучение с отделением тестовых узлов от обучающих."""
import json
import platform

import joblib
import lightgbm
import sklearn
from lightgbm import LGBMClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score

from irpss.classifier import encode
from irpss.dataset import dataset_hash, load_dataset, summary
from irpss.paths import MODELS


def train():
    rows = load_dataset()
    features = encode(rows)
    labels = [r["target"] for r in rows]
    # 5 полных узлов (200 часовых срезов) не встречаются при обучении.
    held_nodes = {2, 6, 11, 18, 24}
    train_ids = [i for i, r in enumerate(rows) if r["node_id"] not in held_nodes]
    test_ids = [i for i, r in enumerate(rows) if r["node_id"] in held_nodes]
    models = {
        "lightgbm": LGBMClassifier(n_estimators=200, learning_rate=0.07, num_leaves=15,
                                   min_child_samples=12, random_state=42, n_jobs=2, verbosity=-1),
        "random_forest": RandomForestClassifier(n_estimators=200, max_depth=10,
                                                random_state=42, n_jobs=2, class_weight="balanced"),
    }
    MODELS.mkdir(exist_ok=True)
    report = {"dataset": summary(rows), "dataset_sha256": dataset_hash(), "seed": 42,
              "train_rows": len(train_ids), "test_rows": len(test_ids), "test_nodes": sorted(held_nodes),
              "split": "grouped_by_node; saved models fitted only on 800 training rows",
              "features": list(features.columns),
              "versions": {"python": platform.python_version(), "sklearn": sklearn.__version__,
                           "lightgbm": lightgbm.__version__}, "models": {}}
    classes = ["normal", "post_emergency", "emergency"]
    for name, model in models.items():
        model.fit(features.iloc[train_ids], [labels[i] for i in train_ids])
        y_test = [labels[i] for i in test_ids]
        predicted = model.predict(features.iloc[test_ids])
        report["models"][name] = {
            "accuracy": accuracy_score(y_test, predicted),
            "f1_weighted": f1_score(y_test, predicted, average="weighted"),
            "classes": classes,
            "confusion_matrix": confusion_matrix(y_test, predicted, labels=classes).tolist(),
            "classification_report": classification_report(y_test, predicted, output_dict=True, zero_division=0),
            "feature_importances": dict(zip(features.columns, map(float, model.feature_importances_))),
        }
        joblib.dump({"model": model, "features": list(features.columns), "dataset_sha256": dataset_hash()},
                    MODELS / f"{name}.joblib", compress=3)
        print(f"{name}: accuracy={report['models'][name]['accuracy']:.3f}, "
              f"F1={report['models'][name]['f1_weighted']:.3f}")
    (MODELS / "metrics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    train()
