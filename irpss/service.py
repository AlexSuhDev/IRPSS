from copy import deepcopy

from .classifier import Classifiers
from .dataset import dataset_hash, load_dataset
from .diagnostics import diagnose
from .optimizer import DEFAULT_WEIGHTS, optimize
from .scenarios import current_rows
from .storage import Storage


class MonitorService:
    def __init__(self, storage=None):
        self.dataset = load_dataset()
        self.models = Classifiers()
        self.storage = storage or Storage()

    def classify(self, rows, mode="demo", scenario="earth"):
        rows = deepcopy(rows)
        if mode == "demo":
            predictions = [("emergency" if row.get("injected_fault") else "normal", None) for row in rows]
        else:
            predictions = self.models.predict(rows, mode)
        for row, (label, confidence) in zip(rows, predictions):
            row["predicted"] = label
            row["confidence"] = confidence
            row["diagnostics"] = diagnose(row) if label == "emergency" else []
        current = current_rows(rows)
        faults = [row["node_id"] for row in current if row["predicted"] == "emergency"]
        return {"rows": rows, "current": current, "faults": faults, "mode": mode,
                "scenario": scenario, "dataset_sha256": dataset_hash()}

    def run(self, rows, mode="demo", scenario="earth", *, seed=42, progress=None, weights=DEFAULT_WEIGHTS):
        result = self.classify(rows, mode, scenario)
        if progress:
            progress("classified", result)
        alternatives, stats = optimize(result["faults"], seed=seed, weights=weights,
                                       progress=lambda g, total, found: progress(
                                           "genetic", {"generation": g, "total": total, "found": found}) if progress else None)
        run_id = self.storage.save_run(result, alternatives, stats)
        return {"run_id": run_id, "result": result, "alternatives": alternatives, "stats": stats}
