"""SQLite layer for the Cloud API (task B4).

Tables store the raw contract messages (telemetry -> mesures, alert -> alertes).
Dedup: a resend of the same (bldg, seq, ts_ms) is ignored (INSERT OR IGNORE + unique index).
"""
import json
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS mesures(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms INTEGER,
    bldg TEXT,
    seq INTEGER,
    kind TEXT,
    payload TEXT
);
CREATE TABLE IF NOT EXISTS alertes(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms INTEGER,
    bldg TEXT,
    seq INTEGER,
    kind TEXT,
    payload TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_mesures_bldg_seq_ts
    ON mesures(bldg, seq, ts_ms);
CREATE UNIQUE INDEX IF NOT EXISTS ux_alertes_bldg_seq_ts
    ON alertes(bldg, seq, ts_ms);
"""


def connect(path):
    """Open a sqlite3 connection (thread-safe) and ensure the schema exists."""
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    init_db(conn)
    return conn


def init_db(conn):
    conn.executescript(SCHEMA)
    conn.commit()


def insert_mesure(conn, msg) -> bool:
    """Insert a telemetry message. True if a new row was created, False if duplicate."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO mesures(ts_ms,bldg,seq,kind,payload) VALUES (?,?,?,?,?)",
        (int(msg["ts_ms"]), msg["bldg"], msg.get("seq"), "telemetry", json.dumps(msg)),
    )
    conn.commit()
    return cur.rowcount > 0


def insert_alerte(conn, msg) -> bool:
    """Insert an alert message. True if a new row was created, False if duplicate."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO alertes(ts_ms,bldg,seq,kind,payload) VALUES (?,?,?,?,?)",
        (int(msg["ts_ms"]), msg["bldg"], msg.get("seq"), "alert", json.dumps(msg)),
    )
    conn.commit()
    return cur.rowcount > 0


def latest_per_building(conn, bldg=None):
    """Latest stored message per building (or for bldg). Returns [{id, payload}, ...]."""
    rows = conn.execute(
        "SELECT id, bldg, payload FROM ("
        "  SELECT id, bldg, payload FROM mesures"
        "  UNION ALL"
        "  SELECT id, bldg, payload FROM alertes"
        ") ORDER BY id DESC"
    ).fetchall()
    out, seen = [], set()
    for id_, b, payload in rows:
        if bldg is not None and b != bldg:
            continue
        if b in seen:
            continue
        seen.add(b)
        out.append({"id": id_, "payload": json.loads(payload)})
    return out