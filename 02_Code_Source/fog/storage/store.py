"""Fog local storage (SQLite): every accepted message, every rejected one (with the reason), every Fog decision.
One file, no server: the Fog keeps working when the Cloud is unreachable (store-and-forward source for Jalon 3).
"""
import json
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS telemetry (id INTEGER PRIMARY KEY, rx_ms INTEGER, bldg TEXT, node TEXT, seq INTEGER,
  ts_ms INTEGER, rms_g REAL, peak_g REAL, crest REAL, f_hz REAL, t_c REAL, rh REAL, crack_mm REAL, flags INTEGER,
  valid INTEGER, d_hat REAL, raw TEXT);
CREATE TABLE IF NOT EXISTS alert (id INTEGER PRIMARY KEY, rx_ms INTEGER, bldg TEXT, node TEXT, seq INTEGER, ts_ms INTEGER,
  type TEXT, value REAL, threshold REAL, latency_us INTEGER, flags INTEGER, raw TEXT);
CREATE TABLE IF NOT EXISTS status (id INTEGER PRIMARY KEY, rx_ms INTEGER, bldg TEXT, node TEXT, state TEXT, raw TEXT);
CREATE TABLE IF NOT EXISTS fog_state (id INTEGER PRIMARY KEY, rx_ms INTEGER, bldg TEXT, state INTEGER, f_med_hz REAL,
  f_comp_hz REAL, resid_rel REAL, n_valid INTEGER, raw TEXT);
CREATE TABLE IF NOT EXISTS reject (id INTEGER PRIMARY KEY, rx_ms INTEGER, topic TEXT, reason TEXT, raw TEXT);
CREATE INDEX IF NOT EXISTS ix_tel ON telemetry(bldg, ts_ms);
"""


class Store:
    def __init__(self, path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.executescript(SCHEMA)

    @staticmethod
    def now():
        return int(time.time() * 1000)

    def telemetry(self, bldg, m, valid, d_hat):
        self.db.execute("INSERT INTO telemetry VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (self.now(), bldg, m["node"], m["seq"], m["ts_ms"], m["rms_g"], m["peak_g"], m["crest"], m["f_hz"],
                         m["t_c"], m["rh"], m["crack_mm"], m["flags"], int(valid), d_hat, json.dumps(m)))
        self.db.commit()

    def alert(self, bldg, m):
        self.db.execute("INSERT INTO alert VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?)",
                        (self.now(), bldg, m["node"], m["seq"], m["ts_ms"], m["type"], m["value"], m["threshold"],
                         m.get("latency_us"), m["flags"], json.dumps(m)))
        self.db.commit()

    def status(self, bldg, m):
        self.db.execute("INSERT INTO status VALUES (NULL,?,?,?,?,?)", (self.now(), bldg, m["node"], m["state"], json.dumps(m)))
        self.db.commit()

    def fog_state(self, m):
        self.db.execute("INSERT INTO fog_state VALUES (NULL,?,?,?,?,?,?,?,?)",
                        (self.now(), m["bldg"], m["state"], m["f_med_hz"], m.get("f_comp_hz"), m.get("resid_rel"),
                         m["n_valid"], json.dumps(m)))
        self.db.commit()

    def reject(self, topic, reason, raw):
        self.db.execute("INSERT INTO reject VALUES (NULL,?,?,?,?)", (self.now(), topic, reason, raw[:2000]))
        self.db.commit()

    def count(self, table, where="1=1"):
        return self.db.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]
