"""Cloud API tests (B4 extended D6/D7/D9/D10). Run from the repo root:
    python -m pytest 02_Code_Source/cloud/api/tests -q
Bodies are the contract examples (contract/examples), so the API is tested on real contract messages.
"""
import copy
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[2]
EX = SRC / "contract" / "examples"

# 1) DB and models folder in a temporary place, key "cloud"
tmp = tempfile.mkdtemp(prefix="infrasense_b4_")
os.environ["DB_PATH"] = str(Path(tmp) / "cloud.db")
os.environ["MODEL_DIR"] = str(Path(tmp) / "models")
os.environ["CLOUD_API_KEY"] = "cloud"

# 2) then import the app
sys.path.insert(0, str(HERE.parent))
from fastapi.testclient import TestClient  # noqa: E402
import main  # noqa: E402

client = TestClient(main.app)
K = {"X-API-Key": "cloud"}


def ex(name):
    return json.loads((EX / f"{name}.json").read_text(encoding="utf-8"))


TELEMETRY, ALERT, FOG_STATE, STATUS = ex("telemetry"), ex("alert"), ex("fog_state"), ex("status_online")


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


def test_etat_without_key_401():
    assert client.get("/api/etat").status_code == 401


def test_etat_wrong_key_401():
    assert client.get("/api/etat", headers={"X-API-Key": "wrong"}).status_code == 401


def test_post_without_key_401():
    assert client.post("/api/mesures", json=TELEMETRY).status_code == 401


def test_etat_with_key_ok():
    r = client.get("/api/etat", headers=K)
    assert r.status_code == 200
    assert r.json() == []


def test_post_mesure_first():
    r = client.post("/api/mesures", json=TELEMETRY, headers=K)
    assert r.status_code == 200
    assert r.json() == {"ok": True, "duplicate": False}


def test_post_mesure_duplicate():
    r = client.post("/api/mesures", json=TELEMETRY, headers=K)
    assert r.json() == {"ok": True, "duplicate": True}


def test_post_mesure_invalid_422():
    bad = copy.deepcopy(TELEMETRY); bad["crest"] = 3.0          # crest != peak/rms: contract rule
    assert client.post("/api/mesures", json=bad, headers=K).status_code == 422
    bad = copy.deepcopy(TELEMETRY); del bad["seq"]
    assert client.post("/api/mesures", json=bad, headers=K).status_code == 422


def test_post_alerte_first():
    r = client.post("/api/alertes", json=ALERT, headers=K)
    assert r.json() == {"ok": True, "duplicate": False}


def test_post_alerte_duplicate():
    r = client.post("/api/alertes", json=ALERT, headers=K)
    assert r.json() == {"ok": True, "duplicate": True}


def test_post_etat_and_message_id_dedup():
    h = dict(K, **{"X-Message-Id": "state:building1:1796457700000"})
    assert client.post("/api/etats", json=FOG_STATE, headers=h).json() == {"ok": True, "duplicate": False}
    assert client.post("/api/etats", json=FOG_STATE, headers=h).json() == {"ok": True, "duplicate": True}


def test_post_statut():
    body = dict(STATUS, bldg="building1")
    assert client.post("/api/statuts", json=body, headers=K).json() == {"ok": True, "duplicate": False}
    assert client.post("/api/statuts", json=STATUS, headers=K).status_code == 422     # bldg missing


def test_etat_after_post():
    r = client.get("/api/etat", headers=K).json()
    assert len(r) == 1                                                  # one building
    b = r[0]
    assert b["bldg"] == "building1" and b["payload"]["seq"] in (TELEMETRY["seq"], ALERT["seq"])
    assert b["etat"]["state"] == FOG_STATE["state"] and b["statut"]["state"] == "online"


def test_history_routes():
    assert len(client.get("/api/historique?bldg=building1", headers=K).json()) == 1
    assert len(client.get("/api/mesures?bldg=building1", headers=K).json()) == 1
    assert client.get("/api/alertes", headers=K).json()[0]["type"] == ALERT["type"]
    c = client.get("/api/compteurs", headers=K).json()
    assert (c["mesures"], c["alertes"], c["etats"], c["statuts"]) == (1, 1, 1, 1)


def test_couches():
    c = client.get("/api/couches", headers=K).json()
    assert c["fog"]["active"] is True                                   # something arrived < 60 s ago
    assert c["edge"][0]["status"] == "online" and c["cloud"]["fog_model_latest"] is None


def test_modele_latest_404():
    assert client.get("/api/modele/latest", headers=K).status_code == 404
    assert client.get("/api/modele/latest/metadata", headers=K).status_code == 404


def test_modele_latest_served():
    d = Path(os.environ["MODEL_DIR"]); d.mkdir(parents=True, exist_ok=True)
    (d / "fog_v1.joblib").write_bytes(b"fake-model")
    meta = {"model_version": "fog-v1", "file": "fog_v1.joblib", "sha256": "abc"}
    (d / "fog_v1.json").write_text(json.dumps(meta)); (d / "metadata.json").write_text(json.dumps(meta))
    r = client.get("/api/modele/latest", headers=K)
    assert r.status_code == 200 and r.content == b"fake-model" and r.headers["X-Model-Version"] == "fog-v1"
    assert client.get("/api/modele/latest/metadata", headers=K).json()["model_version"] == "fog-v1"
    assert [m["model_version"] for m in client.get("/api/modele/versions", headers=K).json()] == ["fog-v1"]


def test_modele_edge_publish_newer_only():
    assert client.get("/api/modele/edge", headers=K).status_code == 404
    cmd = {"schema": 1, "version": "edge-0.2.1", "params": {"shock_g": 0.06}}
    assert client.post("/api/modele/edge", json=cmd, headers=K).json() == {"ok": True, "version": "edge-0.2.1"}
    assert client.get("/api/modele/edge", headers=K).json() == cmd
    assert client.post("/api/modele/edge", json=cmd, headers=K).status_code == 409        # not newer
    bad = {"schema": 1, "version": "edge-0.3.0", "params": {"wifi_pass": "x"}}
    assert client.post("/api/modele/edge", json=bad, headers=K).status_code == 422        # unknown param
    assert client.post("/api/modele/edge", json=cmd).status_code == 401


def test_alerte_option_b_trigger_kept():
    """Jalon 3 option B: a model-only shock alert (below the rule threshold) is stored with its trigger, as sent."""
    a = ex("alert_model")
    assert client.post("/api/alertes", json=a, headers=K).json() == {"ok": True, "duplicate": False}
    got = [x for x in client.get("/api/alertes?bldg=building1", headers=K).json() if x["seq"] == a["seq"]]
    assert len(got) == 1 and got[0]["trigger"] == "model" and got[0]["value"] < got[0]["threshold"]
    assert client.get("/api/alertes", headers=K).json()[0]["trigger"] in ("model", "both")
