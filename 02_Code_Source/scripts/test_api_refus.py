"""D10 (Sabrina): refusal tests of the Cloud API key (CdC 4.3 "authentification et contrôle d'accès").
For EVERY protected route: no X-API-Key -> 401, wrong key -> 401, empty key -> 401, right key -> not 401.
/health stays open (Docker healthcheck). Exit 0 = all PASS.

  python 02_Code_Source/scripts/test_api_refus.py --inprocess          # offline: the app in a TestClient (run_all_checks)
  python 02_Code_Source/scripts/test_api_refus.py --url http://localhost:8000   # the running container (key from .env)
"""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
EX = SRC / "contract" / "examples"

# (method, route, body) - every route of cloud/api/main.py except /health
ROUTES = [
    ("GET", "/api/etat", None), ("GET", "/api/etat?bldg=building1", None), ("GET", "/api/historique", None),
    ("GET", "/api/mesures", None), ("GET", "/api/alertes", None), ("GET", "/api/compteurs", None),
    ("GET", "/api/couches", None), ("GET", "/api/modele/latest", None), ("GET", "/api/modele/latest/metadata", None),
    ("GET", "/api/modele/versions", None), ("GET", "/api/modele/edge", None),
    ("POST", "/api/mesures", "telemetry"), ("POST", "/api/alertes", "alert"), ("POST", "/api/etats", "fog_state"),
    ("POST", "/api/statuts", "status_online"), ("POST", "/api/modele/edge", "cmd_model"),
]


def body(name):
    if name is None:
        return None
    b = json.loads((EX / f"{name}.json").read_text(encoding="utf-8"))
    return dict(b, bldg="building1") if name == "status_online" else b


def http_client(url):
    import urllib.error
    import urllib.request

    def call(method, route, headers, js):
        req = urllib.request.Request(url.rstrip("/") + route, method=method,
                                     data=json.dumps(js).encode() if js is not None else None,
                                     headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
    return call


def inprocess_client():
    tmp = tempfile.mkdtemp(prefix="infrasense_d10_")
    os.environ.update(DB_PATH=str(Path(tmp) / "cloud.db"), MODEL_DIR=str(Path(tmp) / "models"),
                      CLOUD_API_KEY="d10-right-key")
    sys.path.insert(0, str(SRC / "cloud" / "api"))
    from fastapi.testclient import TestClient
    import main
    tc = TestClient(main.app)

    def call(method, route, headers, js):
        return tc.request(method, route, headers=headers, json=js).status_code
    return call, "d10-right-key"


def env_key():
    p = SRC / ".env"
    if os.environ.get("CLOUD_API_KEY"):
        return os.environ["CLOUD_API_KEY"]
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.startswith("CLOUD_API_KEY="):
                return line.split("=", 1)[1].strip()
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--inprocess", action="store_true")
    a = ap.parse_args()
    if a.inprocess:
        call, key = inprocess_client()
        where = "in-process TestClient"
    else:
        call, key = http_client(a.url), env_key()
        where = a.url
    print(f"D10 API refusal tests on {where} ({len(ROUTES)} protected routes)")
    res = []

    def check(ok, what):
        res.append(ok); print(f"{'PASS' if ok else 'FAIL'} {what}")

    check(call("GET", "/health", {}, None) == 200, "/health open without key (healthcheck) -> 200")
    for method, route, b in ROUTES:
        js = body(b)
        codes = [call(method, route, h, js) for h in ({}, {"X-API-Key": "wrong-key"}, {"X-API-Key": ""})]
        check(codes == [401, 401, 401], f"{method} {route}: no key / wrong key / empty key -> {codes}")
    for method, route, b in ROUTES:
        if method == "POST" and route == "/api/modele/edge":
            continue                    # would publish Edge parameters on the real Cloud
        code = call(method, route, {"X-API-Key": key}, body(b))
        check(code != 401, f"{method} {route}: right key -> {code} (accepted by the key check)")
    n_fail = res.count(False)
    print(f"D10 API REFUSAL: {len(res) - n_fail}/{len(res)} PASS")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
