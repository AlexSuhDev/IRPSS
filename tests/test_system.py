import math
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from irpss.classifier import Classifiers, encode
from irpss.dataset import dataset_hash, load_dataset, summary
from irpss.diagnostics import diagnose
from irpss.network import (BASE_CLOSED, LINES, NODES, closed_from_switches,
                           equipment_tuple, switch_states)
from irpss.optimizer import analyze_topology, evaluate, optimize
from irpss.scenarios import SCENARIOS, current_rows, make_scenario
from irpss.service import MonitorService
from irpss.storage import Storage


class DatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = load_dataset()

    def test_real_dataset(self):
        stats = summary(self.rows)
        self.assertEqual(stats["rows"], 1000)
        self.assertEqual(stats["nodes"], 25)
        self.assertEqual(stats["classes"], {"normal": 723, "emergency": 160, "post_emergency": 117})
        for node in range(1, 26):
            times = sorted(datetime.fromisoformat(r["timestamp"]) for r in self.rows if r["node_id"] == node)
            self.assertEqual(len(times), 40)
            self.assertTrue(all((b - a).total_seconds() == 3600 for a, b in zip(times, times[1:])))

    def test_scenarios_preserve_source_and_hourly_interval(self):
        for key, scenario in SCENARIOS.items():
            rows = make_scenario(self.rows, key)
            self.assertEqual(len(rows), 18)
            self.assertEqual({r["node_id"] for r in current_rows(rows) if r["injected_fault"]}, scenario["faults"])
            for row in rows:
                original = self.rows[row["source_row"] - 2]
                self.assertEqual(original["node_id"], row["node_id"])
                self.assertEqual(original["I_vvod_A"], row["I_vvod_A"])
                self.assertEqual(original["timestamp"], row["source_timestamp"])
            for node in {r["node_id"] for r in rows}:
                times = sorted(datetime.fromisoformat(r["timestamp"]) for r in rows if r["node_id"] == node)
                self.assertEqual([(b - a).total_seconds() for a, b in zip(times, times[1:])], [3600, 3600])

    def test_five_nodes_and_validation(self):
        self.assertEqual(len(make_scenario(self.rows, "earth", (5, 9, 13, 15, 23))), 15)
        for nodes in [(1, 2), (5, 9, 13, 13, 23), (5, 9, 15, 19, 23), (5, 9, 13, 15, 28)]:
            with self.assertRaises(ValueError):
                make_scenario(self.rows, "earth", nodes)

    def test_fault_parameters_match_scenarios(self):
        expected = {"earth": "3U0_kV", "short": "I_vvod_A", "overload": "load_pct"}
        for key, parameter in expected.items():
            row = next(r for r in make_scenario(self.rows, key) if r["injected_fault"])
            self.assertEqual(diagnose(row)[0]["parameter"], parameter)


class ClassifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = load_dataset()
        cls.models = Classifiers()

    def test_saved_models_real_predictions_and_no_target_leak(self):
        for kind in ("lightgbm", "random_forest"):
            for key in ("earth", "short", "overload"):
                rows = [r for r in make_scenario(self.rows, key) if r["injected_fault"]]
                predictions = self.models.predict(rows, kind)
                self.assertEqual(predictions[0][0], "emergency")
                self.assertGreater(predictions[0][1], 0.6)
            frame = encode(self.rows[:6])
            self.assertTrue({"target", "node_id", "timestamp", "source_row"}.isdisjoint(frame.columns))
            modified = [{**r, "target": "emergency", "node_id": 999} for r in self.rows[:6]]
            self.assertEqual(self.models.predict(self.rows[:6], kind), self.models.predict(modified, kind))
        self.assertEqual(self.models.metrics["dataset_sha256"], dataset_hash())
        self.assertEqual(self.models.metrics["test_nodes"], [2, 6, 11, 18, 24])


class NetworkTests(unittest.TestCase):
    def test_exact_equipment_from_presentation(self):
        self.assertEqual((len(NODES), len(LINES)), (28, 42))
        self.assertEqual(sorted(s for line in LINES.values() for s in line.switches), list(range(1, 71)))
        self.assertEqual(equipment_tuple(13), "Ra13 = (B24, B25, B59, V15, V17, V33, L11)")
        self.assertEqual(equipment_tuple(15), "Ra15 = (B26, B60, B67, V17, V34, V41, L13)")

    def test_invalid_topologies_rejected(self):
        self.assertIsNone(analyze_topology(BASE_CLOSED | {28}, set()))  # Соединение источников.
        self.assertIsNone(analyze_topology(BASE_CLOSED, {13}))  # Авария не изолирована.
        self.assertIsNotNone(evaluate(BASE_CLOSED, set()))

    def test_switch_encoding_isolation(self):
        for faults in [{13}, {15}, {23}, {13, 15}]:
            closed = {i for i in BASE_CLOSED if LINES[i].a not in faults and LINES[i].b not in faults}
            states = switch_states(closed, faults)
            self.assertEqual(len(states), 70)
            self.assertEqual(closed_from_switches(states), closed)


class GeneticTests(unittest.TestCase):
    def test_ranked_distinct_valid_alternatives(self):
        for faults in ([13], [15], [23], [13, 15]):
            items, stats = optimize(faults)
            self.assertEqual(len(items), 6)
            self.assertEqual(len({item.closed for item in items}), 6)
            self.assertEqual([x.score for x in items], sorted((x.score for x in items), reverse=True))
            self.assertGreater(stats["evaluated"], 72)
            self.assertTrue(all(a <= b for a, b in zip(stats["best_curve"], stats["best_curve"][1:])))
            for item in items:
                self.assertEqual(len(item.chromosome), 70)
                self.assertEqual(closed_from_switches(item.chromosome), frozenset(item.closed))
                self.assertIsNotNone(analyze_topology(item.closed, faults))
                self.assertTrue(set(faults).isdisjoint(item.restored))
                self.assertLessEqual(item.max_loading_pct, 100)
                self.assertGreaterEqual(item.min_voltage_kv, 9)
                self.assertTrue(all(0 <= c <= 1 for c in item.criteria))
                self.assertAlmostEqual(item.score, math.prod(item.criteria))
                self.assertEqual(len(item.actions), item.switching_count)
                # Программа переключений сначала размыкает, затем замыкает.
                self.assertEqual([a["state"] for a in item.actions], sorted(a["state"] for a in item.actions))

    def test_reproducibility_and_empty_case(self):
        first, _ = optimize([13], generations=10)
        second, _ = optimize([13], generations=10)
        self.assertEqual([a.to_dict() for a in first], [a.to_dict() for a in second])
        items, _ = optimize([])
        self.assertEqual(items, [])
        items, _ = optimize(list(NODES), generations=2, population_size=8)
        self.assertEqual(items, [])

    def test_custom_weights_and_validation(self):
        items, _ = optimize([13], generations=5, weights=(2, 1, 1, 1, 1, 1))
        self.assertTrue(items)
        for item in items:
            self.assertAlmostEqual(item.score, item.criteria[0] * math.prod(item.criteria))
        for weights in [(1,), (1, 1, -1, 1, 1, 1), (float("nan"), 1, 1, 1, 1, 1)]:
            with self.assertRaises(ValueError):
                optimize([13], weights=weights)


class IntegrationTests(unittest.TestCase):
    def test_demo_classifier_database_and_reopening(self):
        with tempfile.TemporaryDirectory() as temporary:
            storage = Storage(Path(temporary) / "test.sqlite3")
            service = MonitorService(storage)
            for key in ("earth", "short", "overload"):
                rows = make_scenario(service.dataset, key)
                output = service.run(rows, "demo", key)
                self.assertEqual(set(output["result"]["faults"]), SCENARIOS[key]["faults"])
                self.assertEqual(len(output["alternatives"]), 6)
                run, restored, alternatives = storage.load_run(output["run_id"])
                self.assertEqual(len(restored), 18)
                self.assertEqual(len(alternatives), 6)
                storage.select_alternative(output["run_id"], 2)
                self.assertEqual(storage.load_run(output["run_id"])[0]["selected_rank"], 2)
            self.assertEqual(len(storage.history()), 3)
            with storage.connect() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM incidents").fetchone()[0], 3)
                self.assertEqual(db.execute("SELECT count(*) FROM measurements").fetchone()[0], 54)
            for kind in ("lightgbm", "random_forest"):
                result = service.classify(make_scenario(service.dataset, "double"), kind, "double")
                self.assertTrue({13, 15}.issubset(result["faults"]))
            normal = service.run(make_scenario(service.dataset, "normal"), "demo", "normal")
            self.assertEqual(normal["result"]["faults"], [])
            self.assertEqual(normal["alternatives"], [])
            with self.assertRaises(ValueError):
                storage.select_alternative(normal["run_id"], 1)


if __name__ == "__main__":
    unittest.main()
