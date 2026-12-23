"""Fog local storage (SQLite): every accepted message, every rejected one (with the reason), every Fog decision.
One file, no server: the Fog keeps working when the Cloud is unreachable.

Store-and-forward to the Cloud (Jalon 3, task D6): the `outbox` table holds every message the Fog must send to the
Cloud API. A message stays there with sent = 0 until the API answers 2xx, so a Cloud outage loses nothing: the
sender (../service/cloud_sender.py) retries it when the Cloud comes back.
"""
import json
import sqlite3
import threading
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
-- D6: messages waiting for the Cloud. msg_id is unique, so the same message is never queued twice.
CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY, created_ms INTEGER, kind TEXT, msg_id TEXT UNIQUE,
  payload TEXT, sent INTEGER DEFAULT 0, tries INTEGER DEFAULT 0, last_try_ms INTEGER, sent_ms INTEGER, last_error TEXT);
CREATE INDEX IF NOT EXISTS ix_outbox_pending ON outbox(sent, id);
"""


class Store:
    def __init__(self, path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        # Since D6 two threads use this connection (MQTT callbacks + Cloud sender): every access takes the lock.
        self.lock = threading.RLock()
        with self.lock:
            self.db.executescript(SCHEMA)

    @staticmethod
    def now():
        return int(time.time() * 1000)

    def _write(self, sql, params):
        with self.lock:
            cur = self.db.execute(sql, params)
            self.db.commit()
            return cur

    def telemetry(self, bldg, m, valid, d_hat):
        self._write("INSERT INTO telemetry VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (self.now(), bldg, m["node"], m["seq"], m["ts_ms"], m["rms_g"], m["peak_g"], m["crest"], m["f_hz"],
                     m["t_c"], m["rh"], m["crack_mm"], m["flags"], int(valid), d_hat, json.dumps(m)))

    def alert(self, bldg, m):
        self._write("INSERT INTO alert VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?)",
                    (self.now(), bldg, m["node"], m["seq"], m["ts_ms"], m["type"], m["value"], m["threshold"],
                     m.get("latency_us"), m["flags"], json.dumps(m)))

    def status(self, bldg, m):
        self._write("INSERT INTO status VALUES (NULL,?,?,?,?,?)", (self.now(), bldg, m["node"], m["state"], json.dumps(m)))

    def fog_state(self, m):
        self._write("INSERT INTO fog_state VALUES (NULL,?,?,?,?,?,?,?,?)",
                    (self.now(), m["bldg"], m["state"], m["f_med_hz"], m.get("f_comp_hz"), m.get("resid_rel"),
                     m["n_valid"], json.dumps(m)))

    def reject(self, topic, reason, raw):
        self._write("INSERT INTO reject VALUES (NULL,?,?,?,?)", (self.now(), topic, reason, raw[:2000]))

    def count(self, table, where="1=1"):
        with self.lock:
            return self.db.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]

    # ---- D6: outbox for the Cloud (store-and-forward) ----------------------------------------------------------

    def outbox_add(self, kind, msg_id, payload):
        """Queue one message for the Cloud. kind = 'state' | 'alert' | 'status' (it picks the API route).
        msg_id identifies the message everywhere (here and in the Cloud): a second add with the same id is ignored.
        Returns True if the message was queued, False if it was already there."""
        cur = self._write("INSERT OR IGNORE INTO outbox (created_ms, kind, msg_id, payload) VALUES (?,?,?,?)",
                          (self.now(), kind, msg_id, json.dumps(payload)))
        return cur.rowcount == 1

    def outbox_pending(self, limit=50):
        """Oldest unsent messages first, as (id, kind, msg_id, payload dict)."""
        with self.lock:
            rows = self.db.execute("SELECT id, kind, msg_id, payload FROM outbox WHERE sent = 0 ORDER BY id LIMIT ?",
                                   (limit,)).fetchall()
        return [(i, k, mid, json.loads(p)) for i, k, mid, p in rows]

    def outbox_mark_sent(self, row_id):
        self._write("UPDATE outbox SET sent = 1, sent_ms = ?, tries = tries + 1, last_try_ms = ?, last_error = NULL "
                    "WHERE id = ?", (self.now(), self.now(), row_id))

    def outbox_mark_refused(self, row_id, error):
        """The Cloud refused the content (4xx other than key/route): out of the queue, kept with its error (sent = 2)."""
        self._write("UPDATE outbox SET sent = 2, tries = tries + 1, last_try_ms = ?, last_error = ? WHERE id = ?",
                    (self.now(), str(error)[:500], row_id))

    def outbox_mark_failed(self, row_id, error):
        self._write("UPDATE outbox SET tries = tries + 1, last_try_ms = ?, last_error = ? WHERE id = ?",
                    (self.now(), str(error)[:500], row_id))
