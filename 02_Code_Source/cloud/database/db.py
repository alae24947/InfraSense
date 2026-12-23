"""SQLite layer for the Cloud API (task B4, extended for D6 / D7 / D9).

Tables store the contract messages forwarded by the Fog (store-and-forward, fog/service/cloud_sender.py):
    mesures  <- telemetry   (Edge -> Fog -> Cloud)
    alertes  <- alert       (Edge -> Fog -> Cloud)
    etats    <- fog/state   (Fog decision: state 0/1/2, f_comp_hz, model_version)
    statuts  <- status      (Edge online / offline, running firmware and model)
Every row keeps the full JSON payload, the time the Cloud received it (received_ms) and the Fog's X-Message-Id.

Duplicates (D6): a resend must never create a second row. Two guards:
  - msg_id (header X-Message-Id) is unique in every table;
  - mesures/alertes: (bldg, seq, ts_ms) is unique (B4); etats: (bldg, ts_ms) is unique.
INSERT OR IGNORE + unique indexes, so a retry after a lost answer is accepted and stored once.
"""
import json
import sqlite3
import time

TABLES = ("mesures", "alertes", "etats", "statuts")

SCHEMA = """
CREATE TABLE IF NOT EXISTS mesures(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts_ms INTEGER, bldg TEXT, seq INTEGER, kind TEXT, payload TEXT,
    msg_id TEXT, received_ms INTEGER);
CREATE TABLE IF NOT EXISTS alertes(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts_ms INTEGER, bldg TEXT, seq INTEGER, kind TEXT, payload TEXT,
    msg_id TEXT, received_ms INTEGER);
CREATE TABLE IF NOT EXISTS etats(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts_ms INTEGER, bldg TEXT, state INTEGER, f_comp_hz REAL,
    model_version TEXT, payload TEXT, msg_id TEXT, received_ms INTEGER);
CREATE TABLE IF NOT EXISTS statuts(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts_ms INTEGER, bldg TEXT, node TEXT, state TEXT, payload TEXT,
    msg_id TEXT, received_ms INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS ux_mesures_bldg_seq_ts ON mesures(bldg, seq, ts_ms);
CREATE UNIQUE INDEX IF NOT EXISTS ux_alertes_bldg_seq_ts ON alertes(bldg, seq, ts_ms);
CREATE UNIQUE INDEX IF NOT EXISTS ux_etats_bldg_ts ON etats(bldg, ts_ms);
"""
# Created after the migration below (an old cloud.db of B4 has no msg_id column yet).
INDEXES_V2 = """
CREATE UNIQUE INDEX IF NOT EXISTS ux_mesures_msg ON mesures(msg_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_alertes_msg ON alertes(msg_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_etats_msg ON etats(msg_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_statuts_msg ON statuts(msg_id);
CREATE INDEX IF NOT EXISTS ix_etats_bldg ON etats(bldg, ts_ms);
CREATE INDEX IF NOT EXISTS ix_mesures_bldg ON mesures(bldg, ts_ms);
"""


def now_ms():
    return int(time.time() * 1000)


def connect(path):
    """Open a sqlite3 connection (usable from FastAPI's thread pool) and ensure the schema exists."""
    conn = sqlite3.connect(path, check_same_thread=False, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    init_db(conn)
    return conn


def init_db(conn):
    conn.executescript(SCHEMA)
    for t in ("mesures", "alertes"):                       # migration of a B4 database (no msg_id / received_ms)
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}
        for c, typ in (("msg_id", "TEXT"), ("received_ms", "INTEGER")):
            if c not in cols:
                conn.execute(f"ALTER TABLE {t} ADD COLUMN {c} {typ}")
    conn.executescript(INDEXES_V2)
    conn.commit()


def _insert(conn, sql, params) -> bool:
    cur = conn.execute(sql, params)
    conn.commit()
    return cur.rowcount > 0


def insert_mesure(conn, msg, msg_id=None) -> bool:
    """Insert a telemetry message. True if a new row was created, False if duplicate."""
    return _insert(conn, "INSERT OR IGNORE INTO mesures(ts_ms,bldg,seq,kind,payload,msg_id,received_ms) "
                         "VALUES (?,?,?,?,?,?,?)",
                   (int(msg["ts_ms"]), msg["bldg"], msg.get("seq"), "telemetry", json.dumps(msg), msg_id, now_ms()))


def insert_alerte(conn, msg, msg_id=None) -> bool:
    """Insert an alert message. True if a new row was created, False if duplicate."""
    return _insert(conn, "INSERT OR IGNORE INTO alertes(ts_ms,bldg,seq,kind,payload,msg_id,received_ms) "
                         "VALUES (?,?,?,?,?,?,?)",
                   (int(msg["ts_ms"]), msg["bldg"], msg.get("seq"), "alert", json.dumps(msg), msg_id, now_ms()))


def insert_etat(conn, msg, msg_id=None) -> bool:
    """Insert a Fog decision (fog/state message)."""
    return _insert(conn, "INSERT OR IGNORE INTO etats(ts_ms,bldg,state,f_comp_hz,model_version,payload,msg_id,received_ms) "
                         "VALUES (?,?,?,?,?,?,?,?)",
                   (int(msg["ts_ms"]), msg["bldg"], int(msg["state"]), msg.get("f_comp_hz"), msg.get("model_version"),
                    json.dumps(msg), msg_id, now_ms()))


def insert_statut(conn, msg, bldg, msg_id=None) -> bool:
    """Insert an Edge status (online / offline). The status message has no bldg field: it comes from the topic,
    so the Fog adds it to the body it forwards (key 'bldg')."""
    return _insert(conn, "INSERT OR IGNORE INTO statuts(ts_ms,bldg,node,state,payload,msg_id,received_ms) "
                         "VALUES (?,?,?,?,?,?,?)",
                   (msg.get("ts_ms"), bldg, msg["node"], msg["state"], json.dumps(msg), msg_id, now_ms()))


# ---- reads ----------------------------------------------------------------------------------------------------------

def _rows(conn, sql, params=()):
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.row_factory = None


def buildings(conn):
    out = set()
    for t in TABLES:
        out |= {r[0] for r in conn.execute(f"SELECT DISTINCT bldg FROM {t} WHERE bldg IS NOT NULL")}
    return sorted(out)


def latest_per_building(conn, bldg=None):
    """Latest stored message per building (or for bldg), plus its latest Fog state and Edge status.
    Returns [{id, bldg, payload, etat, statut}, ...]: 'id' and 'payload' are the latest telemetry/alert (B4 format)."""
    out = []
    for b in buildings(conn):
        if bldg is not None and b != bldg:
            continue
        last = conn.execute("SELECT id, payload FROM (SELECT id, bldg, payload FROM mesures UNION ALL "
                            "SELECT id, bldg, payload FROM alertes) WHERE bldg = ? ORDER BY id DESC LIMIT 1",
                            (b,)).fetchone()
        etat = conn.execute("SELECT payload, received_ms FROM etats WHERE bldg = ? ORDER BY ts_ms DESC, id DESC LIMIT 1",
                            (b,)).fetchone()
        statut = conn.execute("SELECT payload, received_ms FROM statuts WHERE bldg = ? ORDER BY id DESC LIMIT 1",
                              (b,)).fetchone()
        out.append({"id": last[0] if last else None, "bldg": b,
                    "payload": json.loads(last[1]) if last else None,
                    "etat": dict(json.loads(etat[0]), received_ms=etat[1]) if etat else None,
                    "statut": dict(json.loads(statut[0]), received_ms=statut[1]) if statut else None})
    return out


def last_edge_versions(conn, bldg):
    """fw and model of the latest status of bldg that names them: an 'offline' status (Last Will) carries neither."""
    row = conn.execute("SELECT payload FROM statuts WHERE bldg = ? AND (payload LIKE '%\"fw\"%' OR payload LIKE '%\"model\"%') "
                       "ORDER BY id DESC LIMIT 1", (bldg,)).fetchone()
    p = json.loads(row[0]) if row else {}
    return {"fw": p.get("fw"), "model": p.get("model")}


def history(conn, table, bldg=None, limit=500, since_ms=None):
    """Last `limit` rows of a table (oldest first), payload decoded, with received_ms."""
    assert table in TABLES
    where, params = [], []
    if bldg:
        where.append("bldg = ?"); params.append(bldg)
    if since_ms:
        where.append("ts_ms >= ?"); params.append(int(since_ms))
    sql = (f"SELECT payload, received_ms, bldg FROM {table}" + (" WHERE " + " AND ".join(where) if where else "")
           + " ORDER BY id DESC LIMIT ?")
    rows = conn.execute(sql, (*params, int(limit))).fetchall()
    return [dict(json.loads(p), bldg=b, received_ms=r) for p, r, b in reversed(rows)]


def counts(conn):
    """Rows per table and the last reception time (D6 no-loss test, D7 'Fog actif')."""
    out = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}
    out["last_received_ms"] = max((conn.execute(f"SELECT MAX(received_ms) FROM {t}").fetchone()[0] or 0) for t in TABLES) or None
    return out
