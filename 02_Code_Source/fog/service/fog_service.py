"""InfraSense Fog service: subscribes to the team topics, validates (IT-1 rules), stores in SQLite, decides the
structural state (fog_engine.py) and publishes it on <bldg>/fog/state (QoS 1, retained).

  python 02_Code_Source/fog/service/fog_service.py --local            # our Docker broker, FOG_USER from .env
  python 02_Code_Source/fog/service/fog_service.py --host broker.emqx.io --read-only   # option A: listen only (P21)
Env/.env: MQTT_HOST MQTT_PORT FOG_USER FOG_PASSWORD FOG_K FOG_DB.  Ctrl+C to stop.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import paho.mqtt.client as mqtt

FOG = Path(__file__).resolve().parents[1]
SRC = FOG.parent
sys.path.insert(0, str(FOG / "anomaly_detection")); sys.path.insert(0, str(FOG / "storage")); sys.path.insert(0, str(SRC / "scripts"))
from fog_engine import FogEngine  # noqa: E402
from store import Store  # noqa: E402
from edge_emulator import load_env  # noqa: E402

STATE_NAMES = {0: "Normal", 1: "Surveillance", 2: "Danger"}


def main():
    env = load_env()
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=os.environ.get("MQTT_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("MQTT_PORT", 1883)))
    ap.add_argument("--local", action="store_true", help="authenticate with FOG_USER/FOG_PASSWORD (.env)")
    ap.add_argument("--read-only", action="store_true", help="never publish (public broker, option A)")
    ap.add_argument("--k", type=int, default=int(env.get("FOG_K", 12)))
    ap.add_argument("--db", default=os.environ.get("FOG_DB", str(FOG / "storage" / "fog.sqlite")))
    ap.add_argument("--comp", default=str(FOG / "temperature_compensation" / "compensation_v3.json"))
    ap.add_argument("--rule-only", action="store_true", help="ignore MODELS_DIR, decide with the median rule (D4 fallback)")
    ap.add_argument("--max-seconds", type=float, default=0, help="stop after N s (tests)")
    a = ap.parse_args()

    store = Store(a.db)
    eng = (FogEngine.from_file(a.comp, k=a.k, store=store) if a.rule_only
           else FogEngine.with_latest_model(a.comp, k=a.k, store=store))     # D4: latest model of MODELS_DIR, else rule
    print(f"[FOG] decision: {'model ' + eng.model_version if eng.model_version else 'median rule K=' + str(a.k)}", flush=True)
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"equipe21-fog-{os.getpid()}")
    if a.local:
        c.username_pw_set(env["FOG_USER"], env["FOG_PASSWORD"])

    last_state = {}

    def on_connect(cl, _u, _f, rc, _p):
        print(f"[FOG] connected {a.host}:{a.port} rc={rc} K={a.k} db={a.db} read_only={a.read_only}", flush=True)
        cl.subscribe("m2i2a/equipe21/+/#", qos=1)

    def on_message(cl, _u, msg):
        out = eng.handle(msg.topic, msg.payload, time.time() * 1000)
        if msg.topic.endswith(("/alert", "/status")):
            print(f"[FOG] {msg.topic} {msg.payload.decode('utf-8', 'replace')}", flush=True)
        if out:
            b = out["bldg"]
            change = last_state.get(b) != out["state"]
            last_state[b] = out["state"]
            print(f"[FOG] {b} state={out['state']} ({STATE_NAMES[out['state']]}){' CHANGED' if change else ''} "
                  f"d_med={out['resid_rel']:.4f} f_med={out['f_med_hz']} n_valid={out['n_valid']}", flush=True)
            if not a.read_only:
                cl.publish(f"m2i2a/equipe21/{b}/fog/state", json.dumps(out), qos=1, retain=True)

    c.on_connect, c.on_message = on_connect, on_message
    c.connect(a.host, a.port, keepalive=30)
    t0 = time.time()
    delay, next_try = 1.0, 0.0           # manual loop() never reconnects by itself: retry with backoff 1 -> 30 s
    try:
        while not a.max_seconds or time.time() - t0 < a.max_seconds:
            rc = c.loop(timeout=0.5)
            if rc == mqtt.MQTT_ERR_SUCCESS:
                delay = 1.0
                continue
            if time.time() < next_try:
                time.sleep(0.5)
                continue
            print(f"[FOG] connection lost ({mqtt.error_string(rc)}), reconnecting (next wait {delay:.0f} s)", flush=True)
            try:
                c.reconnect()            # on_connect subscribes again
            except OSError as e:
                print(f"[FOG] reconnect failed: {e}", flush=True)
            next_try, delay = time.time() + delay, min(delay * 2, 30.0)
    except KeyboardInterrupt:
        pass
    print(f"[FOG] stop: {dict(eng.stats)}", flush=True)
    c.disconnect()


if __name__ == "__main__":
    main()
