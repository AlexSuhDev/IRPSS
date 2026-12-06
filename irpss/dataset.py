import csv
import hashlib
import math
from collections import Counter
from datetime import datetime
from pathlib import Path

from .paths import DATASET

ANALOG = ("U_shin_kV", "3U0_kV", "3I0_A", "I_vvod_A", "P_vvod_MW", "Q_vvod_MVAr",
          "cos_phi", "f_Hz", "T_tr_C", "load_pct")
BINARY = ("sw_vvod_pos", "sw_sect_pos", "voltage_in_1", "voltage_in_2", "avr_srabotal",
          "mtz_srabotal", "gas_protect", "arc_protect", "earth_fault", "overheat_tr", "controller_fault")
FEATURES = ANALOG + BINARY
CLASSES = {"normal": "Нормальный", "emergency": "Аварийный", "post_emergency": "Послеаварийный"}
LABELS = {
    "U_shin_kV": ("Напряжение шин", "кВ"), "3U0_kV": ("3U₀", "кВ"),
    "3I0_A": ("3I₀", "А"), "I_vvod_A": ("Ток ввода", "А"),
    "P_vvod_MW": ("Активная мощность", "МВт"), "Q_vvod_MVAr": ("Реактивная мощность", "МВАр"),
    "cos_phi": ("cos φ", ""), "f_Hz": ("Частота", "Гц"),
    "T_tr_C": ("Температура", "°C"), "load_pct": ("Загрузка", "%"),
    "sw_vvod_pos": ("Вводной выключатель", ""), "sw_sect_pos": ("Секционный выключатель", ""),
    "voltage_in_1": ("Напряжение на вводе 1", ""), "voltage_in_2": ("Напряжение на вводе 2", ""),
    "avr_srabotal": ("Срабатывание АВР", ""), "mtz_srabotal": ("Срабатывание МТЗ", ""),
    "gas_protect": ("Газовая защита", ""), "arc_protect": ("Дуговая защита", ""),
    "earth_fault": ("Замыкание на землю", ""), "overheat_tr": ("Перегрев трансформатора", ""),
    "controller_fault": ("Неисправность контроллера", ""),
}


def dataset_hash(path=DATASET):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_dataset(path=DATASET) -> list[dict]:
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=";")
        required = set(FEATURES) | {"node_id", "timestamp", "node_type", "target"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("В датасете отсутствуют обязательные столбцы")
        rows = []
        for index, row in enumerate(reader, 2):
            try:
                row["node_id"] = int(row["node_id"])
                datetime.fromisoformat(row["timestamp"])
                for name in FEATURES:
                    row[name] = float(row[name])
                    if not math.isfinite(row[name]):
                        raise ValueError(f"Не конечное число: {name}")
                    if name in BINARY and row[name] not in (0, 1):
                        raise ValueError(f"ТС {name} должен быть 0 или 1")
                if row["target"] not in CLASSES:
                    raise ValueError("Неизвестный класс")
                row["source_row"] = index
                row["source_timestamp"] = row["timestamp"]
                rows.append(row)
            except (ValueError, KeyError) as error:
                raise ValueError(f"Строка {index}: {error}") from error
    if not rows:
        raise ValueError("Датасет пуст")
    return rows


def summary(rows):
    return {"rows": len(rows), "nodes": len({r["node_id"] for r in rows}),
            "classes": dict(Counter(r["target"] for r in rows)), "interval_hours": 1}
