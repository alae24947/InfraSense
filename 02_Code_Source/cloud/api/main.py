"""InfraSense Cloud API (FastAPI + SQLite). Endpoint names follow the teacher's Annex F.5.

B4 : /health, POST /api/mesures, POST /api/alertes, GET /api/etat, GET /api/modele/latest, API key.
D6 (Fog -> Cloud): POST /api/etats and /api/statuts, X-Message-Id dedup, GET /api/compteurs (no-loss test).
D7 (dashboard):    GET /api/historique, /api/mesures, /api/alertes, /api/couches.
D9 (model update): GET /api/modele/latest/metadata, /api/modele/versions, GET + POST /api/modele/edge.

Every route except /health needs the header X-API-Key = CLOUD_API_KEY (.env); otherwise 401.
POST bodies are contract messages (contract/schemas): checked with scripts/validate_contract.py when it is
available (Docker image, repo), else only the key fields are checked. Invalid body -> 422.
Run: uvicorn main:app --app-dir 02_Code_Source/cloud/api --port 8000   (docs: http://localhost:8000/docs)
"""
import json
import os
import re
import sys
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.security import APIKeyHeader

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1]                                     # 02_Code_Source (repo) or /app (Docker image)
sys.path.insert(0, str(HERE.parent / "database"))
import db  # noqa: E402

try:                                                       # contract validator (repo and Docker image)
    sys.path.insert(0, str(SRC / "scripts"))
    import validate_contract as vc  # noqa: E402
except Exception:                                          # pragma: no cover - minimal install
    vc = None

DB_PATH = os.getenv("DB_PATH", "/data/cloud.db")
MODEL_DIR = Path(os.getenv("MODEL_DIR", os.getenv("MODELS_DIR", "/models")))
API_KEY = os.getenv("CLOUD_API_KEY", "")
EDGE_CMD_FILE = "edge_cmd.json"
FOG_ALIVE_S = int(os.getenv("FOG_ALIVE_S", "60"))         # D7: Fog "active" if it sent something in the last 60 s

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(x_api_key: str = Depends(api_key_header)):
    if not API_KEY or not x_api_key or x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
    return x_api_key


app = FastAPI(title="InfraSense Cloud API", version="1.1.0",
              description="Team 21 - Cloud layer: storage of Fog data, dashboard reads, model distribution.")


def _conn():
    return db.connect(DB_PATH)


def _check(kind, m: dict, required: list[str], bldg=None):
    missing = [f for f in required if f not in m]
    if missing:
        raise HTTPException(status_code=422, detail=f"missing fields: {missing}")
    if vc is not None:
        errs = vc.validate(kind, m, bldg)
        if errs:
            raise HTTPException(status_code=422, detail=f"not a valid {kind} message: {errs[0]}")


def _store(fn, *args):
    conn = _conn()
    try:
        inserted = fn(conn, *args)
    finally:
        conn.close()
    return {"ok": True, "duplicate": not inserted}


@app.get("/health")
def health():
    return {"ok": True}


# ---- ingestion (Fog -> Cloud, D6) -----------------------------------------------------------------------------------

@app.post("/api/mesures", dependencies=[Depends(require_api_key)])
def recevoir_mesure(m: dict, x_message_id: str | None = Header(None)):
    _check("telemetry", m, ["ts_ms", "bldg", "seq"])
    return _store(db.insert_mesure, m, x_message_id)


@app.post("/api/alertes", dependencies=[Depends(require_api_key)])
def recevoir_alerte(m: dict, x_message_id: str | None = Header(None)):
    _check("alert", m, ["ts_ms", "bldg", "seq"])
    return _store(db.insert_alerte, m, x_message_id)


@app.post("/api/etats", dependencies=[Depends(require_api_key)])
def recevoir_etat(m: dict, x_message_id: str | None = Header(None)):
    _check("fog_state", m, ["ts_ms", "bldg", "state"])
    return _store(db.insert_etat, m, x_message_id)


@app.post("/api/statuts", dependencies=[Depends(require_api_key)])
def recevoir_statut(m: dict, x_message_id: str | None = Header(None)):
    """Body = the status message + "bldg" (a status has no bldg field: the Fog adds the one of the topic)."""
    m = dict(m)
    bldg = m.pop("bldg", None)
    if not bldg:
        raise HTTPException(status_code=422, detail="missing fields: ['bldg']")
    _check("status", m, ["node", "state"])
    return _store(db.insert_statut, m, bldg, x_message_id)


# ---- reads (dashboard, D7) ------------------------------------------------------------------------------------------

@app.get("/api/etat", dependencies=[Depends(require_api_key)])
def etat(bldg: str | None = Query(None)):
    """Per building: latest telemetry/alert (id, payload: B4 format), latest Fog state (etat), latest Edge status."""
    conn = _conn()
    try:
        return db.latest_per_building(conn, bldg)
    finally:
        conn.close()


def _history(table, bldg, limit, since_ms):
    conn = _conn()
    try:
        return db.history(conn, table, bldg, limit, since_ms)
    finally:
        conn.close()


@app.get("/api/historique", dependencies=[Depends(require_api_key)])
def historique(bldg: str | None = None, limit: int = Query(500, ge=1, le=20000), since_ms: int | None = None):
    """Fog decisions (state, f_comp_hz, model_version), oldest first."""
    return _history("etats", bldg, limit, since_ms)


@app.get("/api/mesures", dependencies=[Depends(require_api_key)])
def lire_mesures(bldg: str | None = None, limit: int = Query(500, ge=1, le=20000), since_ms: int | None = None):
    return _history("mesures", bldg, limit, since_ms)


@app.get("/api/alertes", dependencies=[Depends(require_api_key)])
def lire_alertes(bldg: str | None = None, limit: int = Query(200, ge=1, le=20000), since_ms: int | None = None):
    return _history("alertes", bldg, limit, since_ms)


@app.get("/api/compteurs", dependencies=[Depends(require_api_key)])
def compteurs():
    """Rows per table + last reception time. Used by the D6 restart test (no message lost)."""
    conn = _conn()
    try:
        return db.counts(conn)
    finally:
        conn.close()


@app.get("/api/couches", dependencies=[Depends(require_api_key)])
def couches():
    """State of the three layers for the dashboard: Edge nodes (online/offline, running model), Fog (active or not,
    model it decides with), Cloud (latest published Fog model, Edge parameters version)."""
    conn = _conn()
    try:
        c = db.counts(conn)
        per_b = db.latest_per_building(conn)
        known = {b["bldg"]: db.last_edge_versions(conn, b["bldg"]) for b in per_b}   # survive an 'offline' status
    finally:
        conn.close()
    now = db.now_ms()
    last = c["last_received_ms"]
    meta = _read_json(MODEL_DIR / "metadata.json")
    edge_cmd = _read_json(MODEL_DIR / EDGE_CMD_FILE)
    edges = []
    for b in per_b:
        st, tel = b["statut"], b["payload"]
        edges.append({"bldg": b["bldg"], "node": (st or {}).get("node") or (tel or {}).get("node"),
                      "status": (st or {}).get("state", "unknown"),
                      "fw": (st or {}).get("fw") or known[b["bldg"]]["fw"],          # last known while offline
                      "model": (st or {}).get("model") or known[b["bldg"]]["model"],
                      "last_message_ms": tel.get("ts_ms") if tel else None})
    fog_model = next((b["etat"].get("model_version") for b in per_b if b["etat"]), None)
    return {"now_ms": now,
            "edge": edges,
            "fog": {"active": bool(last and now - last <= FOG_ALIVE_S * 1000), "last_received_ms": last,
                    "model_version": fog_model, "alive_window_s": FOG_ALIVE_S},
            "cloud": {"ok": True, "fog_model_latest": meta.get("model_version") if meta else None,
                      "fog_model_created_utc": meta.get("created_utc") if meta else None,
                      "edge_params_version": edge_cmd.get("version") if edge_cmd else None,
                      "rows": {k: v for k, v in c.items() if k != "last_received_ms"}}}


# ---- models (D8 writes them, D9 distributes them) -------------------------------------------------------------------

def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _latest_meta():
    meta = _read_json(MODEL_DIR / "metadata.json")
    if meta is None:
        raise HTTPException(status_code=404, detail="no model published yet")
    return meta


@app.get("/api/modele/latest", dependencies=[Depends(require_api_key)])
def modele_latest():
    """The latest Fog model file (fog_vN.joblib); version and sha256 in the headers."""
    meta = _latest_meta()
    file_path = MODEL_DIR / meta["file"]
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail=f"model file missing: {meta['file']}")
    return FileResponse(file_path, media_type="application/octet-stream", filename=meta["file"],
                        headers={"X-Model-Version": meta["model_version"], "X-Model-Sha256": meta.get("sha256", "")})


@app.get("/api/modele/latest/metadata", dependencies=[Depends(require_api_key)])
def modele_latest_metadata():
    """metadata.json of the latest Fog model (contract/schemas/fog_model_metadata.schema.json)."""
    return _latest_meta()


@app.get("/api/modele/versions", dependencies=[Depends(require_api_key)])
def modele_versions():
    """Every published Fog model version (fog_vN.json), oldest first (D8 history)."""
    out = []
    for p in MODEL_DIR.glob("fog_v*.json"):
        m = re.match(r"^fog_v(\d+)\.json$", p.name)
        meta = _read_json(p) if m else None
        if meta:
            out.append((int(m.group(1)), meta))
    return [meta for _, meta in sorted(out, key=lambda x: x[0])]


def _edge_version(v):
    m = re.match(r"^edge-(\d+)\.(\d+)\.(\d+)$", v or "")
    return tuple(int(x) for x in m.groups()) if m else None


@app.get("/api/modele/edge", dependencies=[Depends(require_api_key)])
def modele_edge():
    """Current Edge parameters, as the cmd/model body the Fog publishes (retained) to the nodes (D9)."""
    cmd = _read_json(MODEL_DIR / EDGE_CMD_FILE)
    if cmd is None:
        raise HTTPException(status_code=404, detail="no Edge parameters published yet")
    return cmd


@app.post("/api/modele/edge", dependencies=[Depends(require_api_key)])
def publier_modele_edge(cmd: dict):
    """Publish new Edge parameters (body = cmd/model message). Refused unless valid AND newer (same rule as the
    Edge, P20). The Fog picks it up within 60 s and publishes it on <bldg>/cmd/model."""
    _check("cmd_model", cmd, ["schema", "version", "params"])
    new = _edge_version(cmd["version"])
    cur = _read_json(MODEL_DIR / EDGE_CMD_FILE)
    if new is None:
        raise HTTPException(status_code=422, detail="version must be edge-X.Y.Z")
    if cur and _edge_version(cur.get("version")) and new <= _edge_version(cur["version"]):
        raise HTTPException(status_code=409, detail=f"version {cmd['version']} is not newer than {cur['version']}")
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    tmp = MODEL_DIR / (EDGE_CMD_FILE + ".tmp")
    tmp.write_text(json.dumps(cmd), encoding="utf-8")
    os.replace(tmp, MODEL_DIR / EDGE_CMD_FILE)
    return {"ok": True, "version": cmd["version"]}
