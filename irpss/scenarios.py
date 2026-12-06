from copy import deepcopy
from datetime import datetime, timedelta

SCENARIOS = {
    "earth": {"title": "01 · Замыкание на землю · узел 13", "faults": {13}, "kind": "earth"},
    "short": {"title": "02 · Короткое замыкание · узел 15", "faults": {15}, "kind": "short"},
    "overload": {"title": "03 · Перегрузка · узел 23", "faults": {23}, "kind": "overload"},
    "double": {"title": "04 · Два аварийных узла · 13 и 15", "faults": {13, 15}, "kind": "double"},
    "normal": {"title": "05 · Нормальный режим", "faults": set(), "kind": "normal"},
}
DEFAULT_NODES = (5, 9, 13, 15, 19, 23)


def make_scenario(dataset, key="earth", nodes=DEFAULT_NODES):
    if key not in SCENARIOS:
        raise ValueError("Неизвестный сценарий")
    nodes = tuple(nodes)
    if len(nodes) not in (5, 6) or len(set(nodes)) != len(nodes):
        raise ValueError("Выберите 5 или 6 разных узлов")
    if not all(1 <= node <= 25 for node in nodes):
        raise ValueError("В Класс_1.txt есть измерения только узлов 1–25")
    scenario = SCENARIOS[key]
    if not scenario["faults"].issubset(nodes):
        raise ValueError("Добавьте аварийные узлы сценария в список наблюдаемых")
    result = []
    # Общая ось времени эмуляции. Исходные время и номер строки сохраняются отдельно.
    start = datetime(2026, 12, 6, 10, 0)
    for node in sorted(nodes):
        candidates = [r for r in dataset if r["node_id"] == node]
        normal = [r for r in candidates if r["target"] == "normal"]
        if len(normal) < 3:
            raise ValueError(f"Для узла {node} недостаточно нормальных срезов")
        for hour in range(3):
            row = deepcopy(normal[hour])
            row["timestamp"] = (start + timedelta(hours=hour)).isoformat(sep=" ")
            row["simulated"] = True
            row["injected_fault"] = False
            row["edited"] = False
            if hour == 2 and node in scenario["faults"]:
                # Берем аварийный срез того же узла из исходного датасета.
                emergency = [r for r in candidates if r["target"] == "emergency"]
                fault_kind = "earth" if key == "double" and node == 13 else (
                    "short" if key == "double" else scenario["kind"])
                signal = {"short": "I_vvod_A", "earth": "3U0_kV", "overload": "load_pct"}[fault_kind]
                if not emergency:
                    raise ValueError(f"Для узла {node} нет аварийных примеров")
                source = max(emergency, key=lambda r: r[signal])
                row.update(deepcopy(source))
                row["timestamp"] = (start + timedelta(hours=hour)).isoformat(sep=" ")
                row.update(simulated=True, injected_fault=True, edited=False)
            result.append(row)
    return result


def current_rows(rows):
    latest = {}
    for row in rows:
        if row["node_id"] not in latest or row["timestamp"] > latest[row["node_id"]]["timestamp"]:
            latest[row["node_id"]] = row
    return [latest[node] for node in sorted(latest)]
