"""D9 demo (Sabrina, Fog side; Yasmine checks the Edge side in Wokwi): end-to-end model update.
Publishes a NEW Fog model (retrain.py -> cloud/models, served by the Cloud) and NEW Edge parameters (POST
/api/modele/edge, version = current + 1 patch), then waits until the Fog runs the new model (GET /api/couches).
The Fog (container, or the PC service) polls the Cloud every 60 s, hot-swaps the model and publishes cmd/model
(retained) to every building; the ESP32 prints "[CMD] applied edge-X.Y.Z" and its status.model changes.

  python 02_Code_Source/scripts/d9_model_update_demo.py [--url http://localhost:8000] [--shock-g 0.06] [--skip-retrain]

Wokwi (public broker): the Docker Fog is on the local broker, so ALSO run a Fog on the public broker, which publishes
cmd/model there:  python 02_Code_Source/fog/service/fog_service.py --host broker.emqx.io --cloud-url http://localhost:8000
Log: 03_Simulation/mqtt_logs/<date>_d9_model_update/d9_demo.log (+ save the Fog log and the Wokwi serial monitor).
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
ROOT = SRC.parent
sys.path[:0] = [str(SRC / "scripts"), str(SRC / "ia" / "training"), str(SRC / "fog" / "anomaly_detection")]
from edge_emulator import load_env  # noqa: E402


def main():
    env = load_env()
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--shock-g", type=float, default=0.06)
    ap.add_argument("--skip-retrain", action="store_true", help="only publish new Edge parameters")
    ap.add_argument("--wait-s", type=float, default=150)
    a = ap.parse_args()
    out = ROOT / "03_Simulation" / "mqtt_logs" / f"{date.today()}_d9_model_update"
    out.mkdir(parents=True, exist_ok=True)
    logf = (out / "d9_demo.log").open("a", encoding="utf-8")

    def log(t):
        line = f"[{time.strftime('%H:%M:%S')}] {t}"; print(line, flush=True); logf.write(line + "\n"); logf.flush()

    def api(method, route, body=None):
        req = urllib.request.Request(a.url + route, method=method, data=json.dumps(body).encode() if body else None,
                                     headers={"X-API-Key": env.get("CLOUD_API_KEY", ""), "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    _, before = api("GET", "/api/couches")
    log(f"BEFORE  Cloud fog model={before['cloud']['fog_model_latest']}  Fog runs={before['fog']['model_version']}  "
        f"Edge params={before['cloud']['edge_params_version']}  Edge nodes={[(e['bldg'], e['status'], e['model']) for e in before['edge']]}")

    new_fog = before["cloud"]["fog_model_latest"]
    if not a.skip_retrain:
        import retrain
        meta = retrain.main(["--reason", "D9 end-to-end model update demo", "--force"])   # MODELS_DIR = cloud/models
        new_fog = meta["model_version"]
        log(f"Cloud: published Fog model {new_fog} ({meta['file']}, sha256 {meta['sha256'][:12]}...)")

    cur = before["cloud"]["edge_params_version"] or env.get("EDGE_FW_VERSION", "edge-0.2.0")
    x, y, z = map(int, re.match(r"edge-(\d+)\.(\d+)\.(\d+)", cur).groups())
    cmd = {"schema": 1, "version": f"edge-{x}.{y}.{z + 1}", "params": {"shock_g": a.shock_g}}
    code, body = api("POST", "/api/modele/edge", cmd)
    log(f"Cloud: POST /api/modele/edge {json.dumps(cmd)} -> {code} {body}")

    log(f"waiting up to {a.wait_s:.0f} s for the Fog (polls every 60 s)...")
    t0 = time.time()
    while time.time() - t0 < a.wait_s:
        _, c = api("GET", "/api/couches")
        if c["fog"]["model_version"] == new_fog and (a.skip_retrain or new_fog):
            break
        time.sleep(5)
    _, after = api("GET", "/api/couches")
    ok = after["fog"]["model_version"] == new_fog
    log(f"AFTER   Fog runs={after['fog']['model_version']} (expected {new_fog}) -> {'PASS' if ok else 'not yet'}; "
        f"Edge nodes={[(e['bldg'], e['status'], e['model']) for e in after['edge']]} (expected model {cmd['version']} "
        f"once the ESP32 applied cmd/model)")
    log("Now save: docker compose logs fog | grep MODEL  and the Wokwi serial lines [CMD] applied ... in " + str(out))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
