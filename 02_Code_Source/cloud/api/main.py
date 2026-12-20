"""InfraSense Cloud API (FastAPI + SQLite). Endpoint names follow the teacher's Annex F.5."""
import json
import os
import sys
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.security import APIKeyHeader

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "database"))
import db  # noqa: E402

DB_PATH = os.getenv("DB_PATH", "/data/cloud.db")
MODEL_DIR = Path(os.getenv("MODEL_DIR", "/models"))
API_KEY = os.getenv("CLOUD_API_KEY", "")

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(x_api_key: str = Depends(api_key_header)):
    if not x_api_key or x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
    return x_api_key


app = FastAPI(title="InfraSense Cloud API")


def _require_fields(m: dict, fields: list[str]):
    missing = [f for f in fields if f not in m]
    if missing:
        raise HTTPException(status_code=422, detail=f"missing fields: {missing}")


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/api/mesures", dependencies=[Depends(require_api_key)])
def recevoir_mesure(m: dict):
    _require_fields(m, ["ts_ms", "bldg", "seq"])
    conn = db.connect(DB_PATH)
    try:
        inserted = db.insert_mesure(conn, m)
    finally:
        conn.close()
    return {"ok": True, "duplicate": not inserted}


@app.post("/api/alertes", dependencies=[Depends(require_api_key)])
def recevoir_alerte(m: dict):
    _require_fields(m, ["ts_ms", "bldg", "seq"])
    conn = db.connect(DB_PATH)
    try:
        inserted = db.insert_alerte(conn, m)
    finally:
        conn.close()
    return {"ok": True, "duplicate": not inserted}


@app.get("/api/etat", dependencies=[Depends(require_api_key)])
def etat(bldg: str | None = Query(None)):
    conn = db.connect(DB_PATH)
    try:
        rows = db.latest_per_building(conn, bldg)
    finally:
        conn.close()
    return rows


@app.get("/api/modele/latest", dependencies=[Depends(require_api_key)])
def modele_latest():
    meta_path = MODEL_DIR / "metadata.json"
    if not meta_path.is_file():
        raise HTTPException(status_code=404, detail="no model published yet")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    file_path = MODEL_DIR / meta["file"]
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail=f"model file missing: {meta['file']}")
    return FileResponse(file_path, headers={"X-Model-Version": meta["model_version"]})