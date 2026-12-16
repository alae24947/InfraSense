"""Tiny fake Cloud API for the dashboard (until B4/D6 are merged). Run: uvicorn fake_api:app --port 8000
Serves the same JSON shapes as the contract; data comes from app.sample()."""
import sys, types
sys.modules.setdefault("streamlit", types.SimpleNamespace(cache_data=lambda **k: (lambda f: f), set_page_config=lambda **k: None))  # app.py not imported; sample() copied below
from fastapi import FastAPI
import importlib.util, pathlib, re
src = pathlib.Path(__file__).with_name("app.py").read_text()
ns = {}; exec(re.search(r"def sample\(bldg\):.*?\n\n\n", src, re.S).group(0), {"time": __import__("time")}, ns)
sample = ns["sample"]
app = FastAPI()
@app.get("/health")
def health(): return {"ok": True}
@app.get("/api/etat")
def etat(bldg: str = "building1"): return sample(bldg)["etat"]
@app.get("/api/historique")
def hist(bldg: str = "building1", limit: int = 300): return sample(bldg)["history"][-limit:]
@app.get("/api/alertes")
def alerts(bldg: str = "building1", limit: int = 50): return sample(bldg)["alerts"][:limit]
@app.get("/api/statuts")
def statuts(): return sample("building1")["status"] + sample("building2")["status"]
