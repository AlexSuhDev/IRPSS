"""ГА: турнирная селекция, скрещивание, мутация и восстановление допустимости.

Хромосома содержит 70 выключателей. Проверки: изоляция аварии, радиальность,
раздельное питание от двух источников, ограничения загрузки и напряжения.
Расчет мощности и потерь — приближение для демонстрационной сети.
"""
import math
import random
from dataclasses import asdict, dataclass

from .network import (BASE_CLOSED, BASE_SWITCHES, LINES, NODES, SOCIAL_NODES, SOURCES,
                      closed_from_switches, switch_states)

CRITERIA = (
    ("c1", "Количество переключений"), ("c2", "Тип выключателей"),
    ("c3", "Подключенные потребители"), ("c4", "Социальные потребители"),
    ("c5", "Надежность питания"), ("c6", "Сохранение мощности"),
)
DEFAULT_WEIGHTS = (1.0,) * 6


@dataclass
class Alternative:
    closed: tuple[int, ...]
    chromosome: tuple[int, ...]
    criteria: tuple[float, ...]
    score: float
    switching_count: int
    restored: tuple[int, ...]
    unpowered: tuple[int, ...]
    losses_mw: float
    min_voltage_kv: float
    max_loading_pct: float
    actions: tuple[dict, ...]

    def to_dict(self):
        return asdict(self)


class UnionFind:
    def __init__(self):
        self.parent = {i: i for i in range(29)}

    def find(self, a):
        while a != self.parent[a]:
            self.parent[a] = self.parent[self.parent[a]]
            a = self.parent[a]
        return a

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a == b:
            return False
        self.parent[a] = b
        return True


def analyze_topology(closed, faults):
    closed, faults = set(closed), set(faults)
    uf = UnionFind()
    for source in SOURCES - faults:
        uf.union(0, source)
    adjacency = {node: [] for node in NODES if node not in faults}
    for index in closed:
        line = LINES[index]
        if line.a in faults or line.b in faults:
            return None
        if not uf.union(line.a, line.b):
            return None  # Цикл либо объединение источников.
        adjacency[line.a].append((line.b, index))
        adjacency[line.b].append((line.a, index))
    parent, order, path_reliability = {}, [], {}
    for source in sorted(SOURCES - faults):
        parent[source] = (None, None)
        path_reliability[source] = 1.0
        pending = [source]
        while pending:
            node = pending.pop()
            order.append(node)
            for other, line in adjacency[node]:
                if other in parent:
                    continue
                parent[other] = (node, line)
                path_reliability[other] = path_reliability[node] * (0.997 if line <= 26 else 0.994)
                pending.append(other)
    power = {node: NODES[node].demand for node in parent}
    flows = {}
    for node in reversed(order):
        upstream, line = parent[node]
        if upstream is not None:
            flows[line] = power[node]
            power[upstream] += power[node]
    voltage = {source: 10.3 for source in SOURCES - faults}
    losses = 0.0
    loading = 0.0
    for node in order:
        upstream, index = parent[node]
        if upstream is None:
            continue
        line = LINES[index]
        flow = flows[index]
        # 3 I²R при cos φ = 0.95; МВт, кВ, Ом.
        losses += flow * flow * line.resistance / (10.3 ** 2 * 0.95 ** 2)
        voltage[node] = voltage[upstream] - flow * line.resistance / 10.3
        loading = max(loading, flow / line.capacity * 100)
    return {"powered": set(parent), "reliability": path_reliability,
            "losses": losses, "min_voltage": min(voltage.values(), default=0.0),
            "max_loading": loading}


def evaluate(closed, faults, weights=DEFAULT_WEIGHTS):
    closed, faults = frozenset(closed), frozenset(faults)
    analysis = analyze_topology(closed, faults)
    if analysis is None or analysis["min_voltage"] < 9.0 or analysis["max_loading"] > 100:
        return None
    states = switch_states(closed, faults)
    changes = [i + 1 for i, (old, new) in enumerate(zip(BASE_SWITCHES, states)) if old != new]
    # Открытие со стороны аварийного узла входит в общее число операций.
    c1 = (70 - len(changes)) / 70
    # Выключатели 1–16 и 53–54 считаются дистанционно управляемыми в эмуляторе.
    remote = set(range(1, 17)) | {53, 54}
    c2 = sum(1.0 if switch in remote else 0.85 for switch in changes) / len(changes) if changes else 1.0
    consumers = {i for i, n in NODES.items() if n.demand > 0}
    restored = consumers & analysis["powered"]
    c3 = len(restored) / len(consumers)
    c4 = len(SOCIAL_NODES & restored) / len(SOCIAL_NODES)
    c5 = sum(analysis["reliability"].get(i, 0) for i in restored) / len(restored) if restored else 0.0
    supplied = sum(NODES[i].demand for i in restored)
    # Потери переводятся в критерий максимизации: меньше потерь => выше c6.
    c6 = max(0.0, 1 - analysis["losses"] / supplied) if supplied else 0.0
    criteria = (c1, c2, c3, c4, c5, c6)
    score = math.prod(c ** p for c, p in zip(criteria, weights))
    actions = []
    switch_line = {switch: line for line in LINES.values() for switch in line.switches}
    for switch in sorted(changes, key=lambda s: (states[s - 1], s)):
        line = switch_line[switch]
        actions.append({"switch": switch, "state": states[switch - 1], "line": line.id,
                        "nodes": [line.a, line.b],
                        "action": "Замкнуть" if states[switch - 1] else "Разомкнуть"})
    return Alternative(tuple(sorted(closed)), states, criteria, score, len(changes),
                       tuple(sorted(restored)), tuple(sorted(consumers - restored)),
                       analysis["losses"], analysis["min_voltage"], analysis["max_loading"], tuple(actions))


def repair(chromosome, faults, rng):
    """Проекция потомка на радиальный лес с разделенными источниками."""
    requested = closed_from_switches(chromosome)
    uf = UnionFind()
    for source in SOURCES - set(faults):
        uf.union(0, source)
    eligible = [line for line in LINES.values() if line.a not in faults and line.b not in faults]
    priority = {line.id: (int(line.id in requested), rng.random()) for line in eligible}
    eligible.sort(key=lambda line: priority[line.id], reverse=True)
    closed = []
    for line in eligible:
        if uf.union(line.a, line.b):
            closed.append(line.id)
    return switch_states(closed, faults)


def optimize(faults, *, seed=42, population_size=72, generations=75, limit=6,
             weights=DEFAULT_WEIGHTS, progress=None):
    faults = frozenset(faults)
    if not faults:
        return [], {"generations": 0, "evaluated": 0, "reason": "Нет аварийных узлов"}
    if not faults.issubset(NODES):
        raise ValueError("Неизвестный аварийный узел")
    if population_size < 8 or generations < 1 or limit < 1:
        raise ValueError("Недопустимые параметры генетического алгоритма")
    if len(weights) != 6 or not all(math.isfinite(p) and p > 0 for p in weights):
        raise ValueError("Укажите шесть положительных конечных весов")
    rng = random.Random(seed)
    population = [repair(BASE_SWITCHES, faults, rng)]
    for _ in range(population_size - 1):
        genes = tuple(int(rng.random() < 0.74) for _ in range(70))
        population.append(repair(genes, faults, rng))
    cache, archive = {}, {}

    def fitness(genes):
        if genes not in cache:
            item = evaluate(closed_from_switches(genes), faults, weights)
            cache[genes] = item
            if item is not None:
                archive[item.closed] = item
        return cache[genes].score if cache[genes] is not None else -1.0

    best_curve = []
    for generation in range(generations):
        population.sort(key=lambda genes: (-fitness(genes), genes))
        best_curve.append(max(0.0, fitness(population[0])))
        if progress and generation % 5 == 0:
            progress(generation + 1, generations, len(archive))
        # Элитизм и турнирный отбор. Новые случайные особи поддерживают разнообразие.
        next_population = list(population[:6])
        while len(next_population) < population_size:
            if rng.random() < 0.10:
                child = [int(rng.random() < 0.65) for _ in range(70)]
            else:
                a = max(rng.sample(population, 4), key=fitness)
                b = max(rng.sample(population, 4), key=fitness)
                cut = rng.randrange(1, 70)
                child = list(a[:cut] + b[cut:])
                for index in range(70):
                    if rng.random() < 0.035:
                        child[index] = 1 - child[index]
            next_population.append(repair(child, faults, rng))
        population = next_population
    for genes in population:
        fitness(genes)
    ranked = sorted(archive.values(), key=lambda item: (-item.score, item.closed))[:limit]
    return ranked, {"generations": generations, "population": population_size,
                    "evaluated": len(cache), "feasible": len(archive), "seed": seed,
                    "weights": list(weights), "best_curve": best_curve,
                    "reason": "" if ranked else "Допустимые схемы не найдены"}
