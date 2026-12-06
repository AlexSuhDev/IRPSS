"""Нумерация оборудования со слайдов 11, 14 и 17 исходной презентации."""
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class Node:
    id: int
    name: str
    x: float
    y: float
    demand: float = 0.0
    social: bool = False


@dataclass(frozen=True)
class Line:
    id: int
    a: int
    b: int
    switches: tuple[int, ...]
    resistance: float
    capacity: float

    @property
    def normally_closed(self):
        return self.id <= 26


NODES = {
    1: Node(1, "ПС «Р» · 2 СШ", 0.06, 0.52),
    2: Node(2, "ПС «Р» · 1 СШ", 0.06, 0.34),
    3: Node(3, "РП-3 · 1 СШ", 0.19, 0.34),
    4: Node(4, "РП-3 · 2 СШ", 0.19, 0.52),
    27: Node(27, "ТП-6 · 1 СШ", 0.06, 0.86, 0.10),
    28: Node(28, "ТП-6 · 2 СШ", 0.19, 0.86, 0.10),
}
for _start, _y in [(5, 0.14), (6, 0.34), (17, 0.57), (18, 0.77)]:
    for _i in range(6 if _start < 7 else 5):
        _id = _start + 2 * _i
        _tp = (50 + _i) if _start < 7 else (42 + _i)
        NODES[_id] = Node(_id, f"ТП-{_tp} · {1 if _id % 2 else 2} СШ",
                          0.33 + _i * 0.12, _y, 0.10 + (_id % 4) * 0.025,
                          _id in {7, 11, 19, 23})

_spec = [
    (1, 4, (1, 2)), (2, 3, (3, 4)),
    (3, 5, (5, 6)), (4, 6, (7, 8)),
    (3, 17, (9, 10)), (4, 18, (11, 12)),
    (3, 27, (13, 14)), (4, 28, (15, 16)),
    (5, 7, (17, 18)), (6, 8, (27, 28)),
    (7, 9, (19, 20)), (8, 10, (29, 30)),
    (9, 11, (21, 22)), (10, 12, (31, 32)),
    (11, 13, (23, 24)), (12, 14, (33, 34)),
    (13, 15, (25, 26)), (14, 16, (35, 36)),
    (17, 19, (37, 38)), (18, 20, (45, 46)),
    (19, 21, (39, 40)), (20, 22, (47, 48)),
    (21, 23, (41, 42)), (22, 24, (49, 50)),
    (23, 25, (43, 44)), (24, 26, (51, 52)),
    (1, 2, (53,)), (3, 4, (54,)),
    (5, 6, (55,)), (7, 8, (56,)), (9, 10, (57,)),
    (11, 12, (58,)), (13, 14, (59,)), (15, 16, (60,)),
    (17, 18, (61,)), (19, 20, (62,)), (21, 22, (63,)),
    (23, 24, (64,)), (25, 26, (65,)), (27, 28, (66,)),
    (15, 26, (67, 68)), (16, 25, (69, 70)),
]
# R, пропускная способность, нагрузки и надежности — параметры эмулятора.
# В исходных материалах их численные значения не приведены.
LINES = {i: Line(i, a, b, switches, 0.06 + (i % 5) * 0.018,
                 2.8 if i <= 8 else 1.8)
         for i, (a, b, switches) in enumerate(_spec, 1)}
SOURCES = frozenset({1, 2})
BASE_CLOSED = frozenset(i for i, line in LINES.items() if line.normally_closed)
SOCIAL_NODES = frozenset(n.id for n in NODES.values() if n.social)


def incident_lines(node_id: int) -> list[Line]:
    return [line for line in LINES.values() if node_id in (line.a, line.b)]


def equipment(node_id: int) -> dict:
    lines = incident_lines(node_id)
    return {
        "node_id": node_id,
        "name": NODES[node_id].name,
        "switches": sorted(s for line in lines for s in line.switches
                           if len(line.switches) == 1 or
                           (s == line.switches[0] if line.a == node_id else s == line.switches[1])),
        "lines": sorted(line.id for line in lines),
        "loads": [node_id - 2] if node_id >= 5 else [],
        "sources": [node_id] if node_id in SOURCES else [],
    }


def equipment_tuple(node_id: int) -> str:
    e = equipment(node_id)
    parts = ([f"B{s}" for s in e["switches"]] + [f"V{i}" for i in e["lines"]]
             + [f"L{i}" for i in e["loads"]] + [f"Ext{i}" for i in e["sources"]])
    return f"Ra{node_id} = (" + ", ".join(parts) + ")"


def switch_states(closed: Iterable[int], faults: Iterable[int] = ()) -> tuple[int, ...]:
    """70 генов. При изоляции открывается выключатель со стороны аварийного узла."""
    closed, faults = set(closed), set(faults)
    state = [0] * 70
    for line in LINES.values():
        if line.id in closed:
            for switch in line.switches:
                state[switch - 1] = 1
        elif len(line.switches) == 2:
            if line.a not in faults:
                state[line.switches[0] - 1] = 1
            if line.b not in faults and line.a in faults:
                state[line.switches[1] - 1] = 1
    return tuple(state)


BASE_SWITCHES = switch_states(BASE_CLOSED)


def closed_from_switches(states: Iterable[int]) -> frozenset[int]:
    states = tuple(states)
    if len(states) != 70:
        raise ValueError("Хромосома должна содержать 70 состояний выключателей")
    return frozenset(line.id for line in LINES.values()
                     if all(states[s - 1] for s in line.switches))
