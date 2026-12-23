"""InfraSense Fog service: subscribes to the team topics, validates (IT-1 rules), stores in SQLite, decides the
structural state (fog_engine.py) and publishes it on <bldg>/fog/state (QoS 1, retained).

Jalon 3:
  D6  every accepted telemetry / alert / status and every Fog decision is queued in the SQLite outbox and sent to the
      Cloud API by a background thread (cloud_sender.py), with retries: a Cloud outage loses nothing.
  D9  every 60 s: new Fog model on the Cloud -> downloaded, checked, hot-swapped; new Edge parameters on the Cloud ->
      published on <bldg>/cmd/model (QoS 1, retained) (model_updater.py). Without a Cloud: hot reload from MODELS_DIR.

  python 02_Code_Source/fog/service/fog_service.py --local                                  # Docker broker, fog21
  python 02_Code_Source/fog/service/fog_service.py --local --cloud-url http://localhost:8000 # + Cloud (D6, D9)
  python 02_Code_Source/fog/service/fog_service.py --host broker.emqx.io --read-only        # option A: listen only (P21)
Env/.env: MQTT_HOST MQTT_PORT FOG_USER FOG_PASSWORD FOG_K FOG_DB MODELS_DIR CLOUD_URL CLOUD_API_KEY FOG_MODELS_CACHE.
Ctrl+C to stop.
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
sys.path.insert(0, str(FOG / "anomaly_detection")); sys.path.insert(0, str(FOG / "storage"))
sys.path.insert(0, str(FOG / "service")); sys.path.insert(0, str(SRC / "scripts"))
from fog_engine import FogEngine  # noqa: E402
from store import Store  # noqa: E402
from edge_emulator import load_env  # noqa: E402
from cloud_sender import CloudSender  # noqa: E402
from model_updater import ModelUpdater  # noqa: E402
import fog_model_io as fmio  # noqa: E402

STATE_NAMES = {0: "Normal", 1: "Surveillance", 2: "Danger"}
PREFIX = "m2i2a/equipe21"


def log(text):
    print(text, flush=True)


def settings():
    """.env values, overridden by the environment (Docker compose sets CLOUD_URL, FOG_MODELS_CACHE ...)."""
    env = load_env()
    for k, v in os.environ.items():
        if k.startswith(("CLOUD_", "FOG_", "MQTT_", "MODELS_DIR")):
            env[k] = v
    return env


def msg_id(kind, bldg, m, rx_ms):
    """Identifier of a message for the outbox and the Cloud (X-Message-Id): the same message always gets the same id,
    so a QoS 1 redelivery or a retry is stored once."""
    if kind == "status":                 # the Last Will 'offline' has no ts_ms: the reception time identifies it
        return f"status:{bldg}:{m['node']}:{m['state']}:{m.get('ts_ms') or rx_ms}"
    return f"{kind}:{bldg}:{m['node']}:{m['seq']}:{m['ts_ms']}"


def main():
    env = settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=os.environ.get("MQTT_HOST", "localhost"))   # not .env: its value is for Docker
    ap.add_argument("--port", type=int, default=int(os.environ.get("MQTT_PORT", 1883)))
    ap.add_argument("--local", action="store_true", help="authenticate with FOG_USER/FOG_PASSWORD (.env)")
    ap.add_argument("--read-only", action="store_true", help="never publish (public broker, option A)")
    ap.add_argument("--k", type=int, default=int(env.get("FOG_K", 12)))
    ap.add_argument("--db", default=env.get("FOG_DB", str(FOG / "storage" / "fog.sqlite")))
    ap.add_argument("--comp", default=str(FOG / "temperature_compensation" / "compensation_v3.json"))
    ap.add_argument("--rule-only", action="store_true", help="ignore MODELS_DIR, decide with the median rule (D4 fallback)")
    ap.add_argument("--cloud-url", default=env.get("CLOUD_URL", ""), help="Cloud API base URL (D6/D9); empty = no Cloud")
    ap.add_argument("--models-cache", default=env.get("FOG_MODELS_CACHE", ""),
                    help="where the Fog keeps the models downloaded from the Cloud (default MODELS_DIR)")
    ap.add_argument("--poll-s", type=float, default=float(env.get("FOG_MODEL_POLL_S", 60)), help="D9 poll period")
    ap.add_argument("--max-seconds", type=float, default=0, help="stop after N s (tests)")
    a = ap.parse_args()
    env["CLOUD_URL"] = a.cloud_url

    store = Store(a.db)
    models_dir = Path(a.models_cache) if a.models_cache else fmio.MODELS_DIR
    eng = (FogEngine.from_file(a.comp, k=a.k, store=store) if a.rule_only
           else FogEngine.with_latest_model(a.comp, models_dir=models_dir, k=a.k, store=store))  # D4: latest local model
    log(f"[FOG] decision: {'model ' + eng.model_version if eng.model_version else 'median rule K=' + str(a.k)}")

    # D6: Fog -> Cloud store-and-forward
    sender = CloudSender.from_env(store, env, log=log)

    def queue(kind, bldg, m, rx_ms):
        body = dict(m, bldg=bldg) if kind == "status" else m        # a status has no bldg: the Cloud needs it
        store.outbox_add(kind, msg_id(kind, bldg, m, rx_ms), body)
        sender.notify()

    if sender:
        eng.on_accepted = lambda kind, bldg, m: queue(kind, bldg, m, Store.now())
        sender.start()
    else:
        log("[FOG] no CLOUD_URL: data stays in the local SQLite only")

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"equipe21-fog-{os.getpid()}")
    if a.local:
        c.username_pw_set(env["FOG_USER"], env["FOG_PASSWORD"])

    def publish_retained(topic, payload):   # raises if not sent: the updater then retries at its next poll
        rc = c.publish(topic, payload, qos=1, retain=True).rc
        if rc != mqtt.MQTT_ERR_SUCCESS:
            raise OSError(f"MQTT publish {topic} failed rc={rc}")

    # D9: model update (Cloud -> Fog -> Edge); without a Cloud, hot reload from the local models folder (D4)
    updater = None if a.rule_only else ModelUpdater(
        eng, publish=None if a.read_only else publish_retained, base_url=a.cloud_url,
        api_key=env.get("CLOUD_API_KEY", ""), api_header=env.get("CLOUD_API_HEADER", "X-API-Key"),
        cache_dir=models_dir, buildings=sorted(eng.comp), poll_s=a.poll_s, log=log)

    last_state = {}

    def on_connect(cl, _u, _f, rc, _p):
        log(f"[FOG] connected {a.host}:{a.port} rc={rc} K={a.k} db={a.db} read_only={a.read_only} "
            f"cloud={a.cloud_url or 'off'}")
        cl.subscribe(f"{PREFIX}/+/#", qos=1)

    def on_message(cl, _u, msg):
        out = eng.handle(msg.topic, msg.payload, time.time() * 1000)
        if msg.topic.endswith(("/alert", "/status")):
            log(f"[FOG] {msg.topic} {msg.payload.decode('utf-8', 'replace')}")
        if updater and msg.topic.endswith("/status") and b'"online"' in msg.payload:   # D9: brokers without retain
            try:
                edge_model = json.loads(msg.payload).get("model")
            except ValueError:
                edge_model = None
            updater.on_edge_online(msg.topic.split("/")[-2], edge_model)
        if out is None and msg.topic.endswith("/telemetry"):
            b = msg.topic.split("/")[-2]
            w = eng.warming(b) if b in eng.comp else None
            if w:
                log(f"[FOG] {b} warming up: {w[0]}/{w[1]} valid windows, no decision yet")
        if out:
            b = out["bldg"]
            change = last_state.get(b) != out["state"]
            last_state[b] = out["state"]
            log(f"[FOG] {b} state={out['state']} ({STATE_NAMES[out['state']]}){' CHANGED' if change else ''} "
                f"d_med={out['resid_rel']:.4f} f_med={out['f_med_hz']} n_valid={out['n_valid']} "
                f"model={out.get('model_version')}")
            if not a.read_only:
                cl.publish(f"{PREFIX}/{b}/fog/state", json.dumps(out), qos=1, retain=True)
            if sender:
                store.outbox_add("state", f"state:{b}:{out['ts_ms']}", out)
                sender.notify()

    c.on_connect, c.on_message = on_connect, on_message
    c.connect(a.host, a.port, keepalive=30)
    t0 = time.time()
    delay, next_try = 1.0, 0.0           # manual loop() never reconnects by itself: retry with backoff 1 -> 30 s
    try:
        while not a.max_seconds or time.time() - t0 < a.max_seconds:
            if updater and updater.due() and c.is_connected():   # D9: cmd/model published before CONNACK is lost
                updater.poll()           # same thread as the MQTT callbacks: the engine is never used concurrently
            rc = c.loop(timeout=0.5)
            if rc == mqtt.MQTT_ERR_SUCCESS:
                delay = 1.0
                continue
            if time.time() < next_try:
                time.sleep(0.5)
                continue
            log(f"[FOG] connection lost ({mqtt.error_string(rc)}), reconnecting (next wait {delay:.0f} s)")
            try:
                c.reconnect()            # on_connect subscribes again
            except OSError as e:
                log(f"[FOG] reconnect failed: {e}")
            next_try, delay = time.time() + delay, min(delay * 2, 30.0)
    except KeyboardInterrupt:
        pass
    if sender:
        deadline = time.time() + 5       # give the sender a moment to flush what is pending
        while store.count("outbox", "sent = 0") and time.time() < deadline:
            time.sleep(0.2)
        sender.stop()
        log(f"[CLOUD] stop: {sender.stats}, still waiting in outbox: {store.count('outbox', 'sent = 0')}")
    if updater:
        log(f"[MODEL] stop: {updater.stats}")
    log(f"[FOG] stop: {dict(eng.stats)}")
    c.disconnect()


if __name__ == "__main__":
    main()
