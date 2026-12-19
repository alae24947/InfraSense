import os, tempfile
from pathlib import Path

# 1) Pointe la DB et le dossier de modèles vers des emplacements temporaires
tmp = tempfile.mkdtemp(prefix="infrasense_b4_")
os.environ["DB_PATH"] = str(Path(tmp) / "cloud.db")
os.environ["MODEL_DIR"] = str(Path(tmp) / "models")
os.environ["CLOUD_API_KEY"] = "cloud"

# 2) À partir de là, importe l'app
from fastapi.testclient import TestClient
import main

client = TestClient(main.app)

def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True}

def test_etat_without_key_401():
    r = client.get("/api/etat")
    assert r.status_code == 401

def test_etat_wrong_key_401():
    r = client.get("/api/etat", headers={"X-API-Key": "wrong"})
    assert r.status_code == 401

def test_etat_with_key_ok():
    r = client.get("/api/etat", headers={"X-API-Key": "cloud"})
    assert r.status_code == 200
    assert r.json() == []

TELEMETRY = {"schema":1,"node":"node1","bldg":"building1","seq":42,"ts_ms":1796457600000,"fw":"edge-0.1.0","rms_g":0.00424,"peak_g":0.006109,"crest":1.44,"f_hz":6.84,"t_c":20.0,"rh":55.0,"crack_mm":0.42,"flags":32,"n_win":4,"overflow":0}

def test_post_mesure_first():
    r = client.post("/api/mesures", json=TELEMETRY, headers={"X-API-Key": "cloud"})
    assert r.status_code == 200
    assert r.json() == {"ok": True, "duplicate": False}

def test_post_mesure_duplicate():
    r = client.post("/api/mesures", json=TELEMETRY, headers={"X-API-Key": "cloud"})
    assert r.json() == {"ok": True, "duplicate": True}

ALERT = {"schema":1,"node":"node1","bldg":"building1","seq":3,"ts_ms":1796457612340,"type":"shock","value":0.152,"threshold":0.05,"latency_us":850,"flags":48}

def test_post_alerte_first():
    r = client.post("/api/alertes", json=ALERT, headers={"X-API-Key": "cloud"})
    assert r.json() == {"ok": True, "duplicate": False}

def test_post_alerte_duplicate():
    r = client.post("/api/alertes", json=ALERT, headers={"X-API-Key": "cloud"})
    assert r.json() == {"ok": True, "duplicate": True}

def test_etat_after_post():
    r = client.get("/api/etat", headers={"X-API-Key": "cloud"})
    assert len(r.json()) == 1   # the telemetry message for building1

def test_modele_latest_404():
    r = client.get("/api/modele/latest", headers={"X-API-Key": "cloud"})
    assert r.status_code == 404
