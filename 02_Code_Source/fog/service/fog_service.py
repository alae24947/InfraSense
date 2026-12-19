"""InfraSense Fog service: subscribes to the team topics, validates (IT-1 rules), stores in SQLite, decides the
structural state (fog_engine.py) and publishes it on <bldg>/fog/state (QoS 1, retained).

  python 02_Code_Source/fog/service/fog_service.py --local            # our Docker broker, FOG_USER from .env
  python 02_Code_Source/fog/service/fog_service.py --host broker.emqx.io --read-only   # option A: listen only (P21)
Env/.env: MQTT_HOST MQTT_PORT FOG_USER FOG_PASSWORD FOG_K FOG_DB.  Ctrl+C to stop.

Jalon 3 (D6), Fog -> Cloud: with CLOUD_URL set (.env, environment or --cloud-url), every Fog decision and every
accepted Edge alert is queued in the SQLite outbox and sent to the Cloud API by cloud_sender.py, which retries
until the Cloud answers. Without CLOUD_URL the Fog works exactly as before (local only).
Env/.env: CLOUD_URL CLOUD_API_KEY CLOUD_API_HEADER CLOUD_ROUTE_STATE CLOUD_ROUTE_ALERT CLOUD_ROUTE_STATUS CLOUD_TIMEOUT_S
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
sys.path.insert(0, str(FOG / "anomaly_detection")); sys.path.insert(0, str(FOG / "storage")); sys.path.insert(0, str(SRC / "scripts")); sys.path.insert(0, str(FOG / "service"))
from fog_engine import FogEngine  # noqa: E402
from store import Store  # noqa: E402
from edge_emulator import load_env  # noqa: E402
from cloud_sender import CloudSender  # noqa: E402  (same folder)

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
    ap.add_argument("--comp", default=str(FOG / "temperature_compensation" / "compensation_v2.json"))
    ap.add_argument("--max-seconds", type=float, default=0, help="stop after N s (tests)")
    ap.add_argument("--cloud-url", default=None, help="Cloud API base URL (overrides CLOUD_URL; '' = do not send)")
    a = ap.parse_args()

    store = Store(a.db)
    eng = FogEngine.from_file(a.comp, k=a.k, store=store)

    # D6: Cloud settings from .env, overridden by the environment (Docker passes them as variables), then by --cloud-url
    cloud_env = {k: v for k, v in env.items() if k.startswith("CLOUD_")}
    cloud_env.update({k: v for k, v in os.environ.items() if k.startswith("CLOUD_")})
    if a.cloud_url is not None:
        cloud_env["CLOUD_URL"] = a.cloud_url
    sender = CloudSender.from_env(store, cloud_env, log=lambda t: print(t, flush=True))

    def to_cloud(kind, msg_id, payload):
        """Queue a message for the Cloud (kept in SQLite until the Cloud confirms it)."""
        if sender and store.outbox_add(kind, msg_id, payload):
            sender.notify()
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"equipe21-fog-{os.getpid()}")
    if a.local:
        c.username_pw_set(env["FOG_USER"], env["FOG_PASSWORD"])

    last_state = {}

    def on_connect(cl, _u, _f, rc, _p):
        print(f"[FOG] connected {a.host}:{a.port} rc={rc} K={a.k} db={a.db} read_only={a.read_only}", flush=True)
        cl.subscribe("m2i2a/equipe21/+/#", qos=1)

    def on_message(cl, _u, msg):
        n_alert, n_dup, n_status = eng.stats["alert"], eng.stats["duplicate"], eng.stats["status"]
        out = eng.handle(msg.topic, msg.payload, time.time() * 1000)
        if msg.topic.endswith(("/alert", "/status")):
            print(f"[FOG] {msg.topic} {msg.payload.decode('utf-8', 'replace')}", flush=True)
        # D6: forward what the engine accepted (valid against the contract, not a QoS 1 duplicate)
        bldg = msg.topic.split("/")[2]
        if eng.stats["alert"] > n_alert and eng.stats["duplicate"] == n_dup:
            m = json.loads(msg.payload)
            to_cloud("alert", f"alert:{bldg}:{m['node']}:{m['seq']}:{m['ts_ms']}", {**m, "bldg": bldg})
        elif eng.stats["status"] > n_status:
            m = json.loads(msg.payload)
            to_cloud("status", f"status:{bldg}:{m['node']}:{m['state']}:{m.get('ts_ms', int(time.time() * 1000))}",
                     {**m, "bldg": bldg})
        if out:
            b = out["bldg"]
            change = last_state.get(b) != out["state"]
            last_state[b] = out["state"]
            print(f"[FOG] {b} state={out['state']} ({STATE_NAMES[out['state']]}){' CHANGED' if change else ''} "
                  f"d_med={out['resid_rel']:.4f} f_med={out['f_med_hz']} n_valid={out['n_valid']}", flush=True)
            if not a.read_only:
                cl.publish(f"m2i2a/equipe21/{b}/fog/state", json.dumps(out), qos=1, retain=True)
            to_cloud("state", f"state:{b}:{out['ts_ms']}", out)

    c.on_connect, c.on_message = on_connect, on_message
    c.reconnect_delay_set(1, 30)
    c.connect(a.host, a.port, keepalive=30)
    if sender:
        sender.start()
    t0 = time.time()
    try:
        while not a.max_seconds or time.time() - t0 < a.max_seconds:
            c.loop(timeout=0.5)
    except KeyboardInterrupt:
        pass
    if sender:
        sender.stop()
        print(f"[CLOUD] stop: {sender.stats}, still waiting in outbox: {store.count('outbox', 'sent = 0')}", flush=True)
    print(f"[FOG] stop: {dict(eng.stats)}", flush=True)
    c.disconnect()


if __name__ == "__main__":
    main()
