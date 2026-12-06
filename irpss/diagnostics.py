"""Пояснения показаний; правила не подменяют прогноз классификатора."""
from .dataset import LABELS


def diagnose(row) -> list[dict]:
    findings = []

    def add(key, rule, severity, description):
        value = row[key]
        label, unit = LABELS[key]
        findings.append({"parameter": key, "label": label, "value": value, "unit": unit,
                         "rule": rule, "severity": severity, "description": description})

    if row["I_vvod_A"] > 800:
        add("I_vvod_A", "> 800 А", 10, "Признак короткого замыкания")
    if row["U_shin_kV"] < 1:
        add("U_shin_kV", "< 1 кВ", 10, "Потеря напряжения на вводе")
    if row["3U0_kV"] > 2:
        add("3U0_kV", "> 2 кВ", 9, "Признак замыкания на землю")
    if row["3I0_A"] > 10:
        add("3I0_A", "> 10 А", 9, "Ток нулевой последовательности")
    if row["load_pct"] > 110:
        add("load_pct", "> 110 %", 8, "Перегрузка трансформатора")
    if row["T_tr_C"] > 95:
        add("T_tr_C", "> 95 °C", 8, "Перегрев трансформатора")
    for key, text in [("mtz_srabotal", "Сработала МТЗ"), ("earth_fault", "Сигнал «земля»"),
                      ("overheat_tr", "Сигнал перегрева"), ("gas_protect", "Газовая защита"),
                      ("arc_protect", "Дуговая защита"), ("controller_fault", "Сбой контроллера")]:
        if row[key] == 1:
            add(key, "= 1", 5, text)
    if row["f_Hz"] < 49 or row["f_Hz"] > 51:
        add("f_Hz", "вне 49–51 Гц", 3, "Отклонение частоты")
    if not findings:
        findings.append({"parameter": "model", "label": "Совокупность признаков", "value": None,
                         "unit": "", "rule": "прогноз модели", "severity": 0,
                         "description": "Одиночный параметр по правилам эмулятора не выделен"})
    return sorted(findings, key=lambda x: -x["severity"])
