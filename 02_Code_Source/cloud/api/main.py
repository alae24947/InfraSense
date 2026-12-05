"""InfraSense Cloud API (FastAPI + SQLite). Endpoint names follow the teacher's Annex F.5."""
import json
import os
import sqlite3
import threading
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse

DB_PATH = os.getenv("DB_PATH", "/data/cloud.db")
API_KEY = os.getenv("CLOUD_API_KEY", "")
MODEL_DIR = Path(os.getenv("MODEL_DIR", "/models"))

Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
db = sqlite3.connect(DB_PATH, check_same_thread=False)
lock = threading.Lock()
db.execute("PRAGMA journal_mode=WAL")
db.execute("""CREATE TABLE IF NOT EXISTS mesures(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts_ms INTEGER, bldg TEXT, seq INTEGER, kind TEXT,
    event TEXT, state INTEGER, valid INTEGER, payload TEXT)""")
db.execute("CREATE INDEX IF NOT EXISTS ix_bldg_ts ON mesures(bldg, ts_ms)")
db.commit()

app = FastAPI(title="InfraSense Cloud API")


def auth(x_api_key: str = Header(default="")):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(401, "bad API key")


def query(sql, args=()):
    with lock:
        rows = db.execute(sql, args).fetchall()
    return [{**json.loads(p), "id": i} for p, i in rows]


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/api/mesures", dependencies=[Depends(auth)])
def recevoir(m: dict):
    if "ts_ms" not in m or "bldg" not in m:
        raise HTTPException(422, "ts_ms and bldg are required")
    with lock:
        db.execute("INSERT INTO mesures(ts_ms,bldg,seq,kind,event,state,valid,payload) VALUES (?,?,?,?,?,?,?,?)",
                   (int(m["ts_ms"]), m["bldg"], m.get("seq"), m.get("kind", "telemetry"), m.get("event"),
                    m.get("state"), int(bool(m.get("valid"))), json.dumps(m)))
        db.commit()
    return {"ok": True}


@app.get("/api/mesures")
def lister(limit: int = Query(200, ge=1, le=5000), bldg: str | None = None, kind: str | None = None):
    sql, args, where = "SELECT payload,id FROM mesures", [], []
    if bldg:
        where.append("bldg=?"); args.append(bldg)
    if kind:
        where.append("kind=?"); args.append(kind)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT ?"
    return list(reversed(query(sql, (*args, limit))))


@app.get("/api/state")
def etat():
    return query("SELECT payload,id FROM mesures WHERE id IN (SELECT MAX(id) FROM mesures GROUP BY bldg)")


@app.get("/api/modele/latest")
def modele():
    p = MODEL_DIR / "model_fog_latest.joblib"
    if not p.is_file():
        raise HTTPException(404, "no model published yet")
    return FileResponse(p)