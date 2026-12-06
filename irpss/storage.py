import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from .network import LINES, NODES, equipment
from .paths import DATABASE


def json_text(value):
    return json.dumps(value, ensure_ascii=False)


class Storage:
    def __init__(self, path=DATABASE):
        self.path = str(path)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS nodes (id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                    x REAL NOT NULL, y REAL NOT NULL, demand REAL NOT NULL, social INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS lines (id INTEGER PRIMARY KEY, node_a INTEGER REFERENCES nodes(id),
                    node_b INTEGER REFERENCES nodes(id), resistance REAL, capacity REAL);
                CREATE TABLE IF NOT EXISTS switches (id INTEGER PRIMARY KEY, line_id INTEGER REFERENCES lines(id));
                CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
                    scenario TEXT NOT NULL, mode TEXT NOT NULL, faults TEXT NOT NULL, stats TEXT NOT NULL,
                    selected_rank INTEGER, dataset_sha256 TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS measurements (id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id INTEGER NOT NULL REFERENCES runs(id), node_id INTEGER REFERENCES nodes(id),
                    timestamp TEXT NOT NULL, values_json TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS incidents (id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id INTEGER NOT NULL REFERENCES runs(id), node_id INTEGER REFERENCES nodes(id),
                    timestamp TEXT NOT NULL, parameter TEXT NOT NULL, details TEXT NOT NULL, equipment TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS alternatives (run_id INTEGER NOT NULL REFERENCES runs(id),
                    rank INTEGER NOT NULL, score REAL NOT NULL, values_json TEXT NOT NULL,
                    PRIMARY KEY (run_id, rank));
            """)
            db.executemany("INSERT OR IGNORE INTO nodes VALUES (?,?,?,?,?,?)",
                           [(n.id, n.name, n.x, n.y, n.demand, n.social) for n in NODES.values()])
            db.executemany("INSERT OR IGNORE INTO lines VALUES (?,?,?,?,?)",
                           [(l.id, l.a, l.b, l.resistance, l.capacity) for l in LINES.values()])
            db.executemany("INSERT OR IGNORE INTO switches VALUES (?,?)",
                           [(s, l.id) for l in LINES.values() for s in l.switches])

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def save_run(self, result, alternatives, stats):
        with self.connect() as db:
            cursor = db.execute("INSERT INTO runs (created_at,scenario,mode,faults,stats,dataset_sha256) "
                                "VALUES (?,?,?,?,?,?)", (datetime.now().astimezone().isoformat(timespec="seconds"),
                                result["scenario"], result["mode"], json_text(result["faults"]),
                                json_text(stats), result["dataset_sha256"]))
            run_id = cursor.lastrowid
            db.executemany("INSERT INTO measurements (run_id,node_id,timestamp,values_json) VALUES (?,?,?,?)",
                           [(run_id, r["node_id"], r["timestamp"], json_text(r)) for r in result["rows"]])
            for row in result["current"]:
                if row["predicted"] == "emergency":
                    findings = row["diagnostics"]
                    db.execute("INSERT INTO incidents (run_id,node_id,timestamp,parameter,details,equipment) "
                               "VALUES (?,?,?,?,?,?)", (run_id, row["node_id"], row["timestamp"],
                               findings[0]["parameter"], json_text(findings), json_text(equipment(row["node_id"]))))
            db.executemany("INSERT INTO alternatives VALUES (?,?,?,?)",
                           [(run_id, rank, a.score, json_text(a.to_dict()))
                            for rank, a in enumerate(alternatives, 1)])
        return run_id

    def history(self, limit=100):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                "SELECT r.*, (SELECT count(*) FROM alternatives a WHERE a.run_id=r.id) AS alternatives_count "
                "FROM runs r ORDER BY id DESC LIMIT ?", (limit,))]

    def load_run(self, run_id):
        with self.connect() as db:
            run = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            if run is None:
                raise ValueError("Запуск не найден")
            rows = [json.loads(row[0]) for row in db.execute(
                "SELECT values_json FROM measurements WHERE run_id=? ORDER BY node_id,timestamp", (run_id,))]
            alternatives = [json.loads(row[0]) for row in db.execute(
                "SELECT values_json FROM alternatives WHERE run_id=? ORDER BY rank", (run_id,))]
        return dict(run), rows, alternatives

    def select_alternative(self, run_id, rank):
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM alternatives WHERE run_id=? AND rank=?", (run_id, rank)).fetchone():
                raise ValueError("Вариант не найден")
            db.execute("UPDATE runs SET selected_rank=? WHERE id=?", (rank, run_id))
