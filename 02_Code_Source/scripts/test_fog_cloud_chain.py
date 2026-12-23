"""Fog -> Cloud chain test with the REAL Cloud API (tasks D6 + D9), no broker and no Docker needed.
Exit 0 = all PASS.   python 02_Code_Source/scripts/test_fog_cloud_chain.py   (needs dataset_v3.csv: generate_v3.py)

The Cloud API (cloud/api/main.py) runs in uvicorn on a free port, with a temporary database and models folder.
The Fog side is the code of the service: FogEngine + Store outbox + CloudSender thread + ModelUpdater, fed with
contract telemetry built from a dataset v3 sequence (exactly what the service does in on_message, without MQTT).

 1  D9  nothing published on the Cloud: the Fog decides with the rule; fog-v1 published -> the Fog downloads it,
        checks it and switches to it without restart
 2  D9  Edge parameters posted to the Cloud -> published once on every <bldg>/cmd/model, valid cmd_model messages;
        re-sent when an Edge comes online (brokers without retain), a failed publish is retried at the next poll
 3  D6  Cloud stopped in the middle of the stream, restarted: every telemetry, alert, status and Fog decision arrives,
        once each (Cloud row counts = Fog outbox counts, 0 duplicates), and the outbox is empty
 4  D6  the Fog decisions stored in the Cloud carry model_version (B6 / D4)
 5  D9  fog-v2 published -> picked up at the next poll, the next decisions carry fog-v2
 6  D9  a tampered model (sha256 differs) is refused, the Fog keeps fog-v2
"""
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="infrasense_chain_"))
KEY = "chain-test-key"
os.environ.update(DB_PATH=str(TMP / "cloud.db"), MODEL_DIR=str(TMP / "cloud_models"), CLOUD_API_KEY=KEY)
sys.path[:0] = [str(SRC / p) for p in ("cloud/api", "fog/anomaly_detection", "fog/storage", "fog/service", "scripts",
                                       "ia/data_preprocessing", "ia/training")]
import uvicorn                 # noqa: E402
import main as cloud_api       # noqa: E402  the real Cloud API
import cloud_sender            # noqa: E402
import dataset_io as dio       # noqa: E402
import fog_engine as fe        # noqa: E402
import retrain                 # noqa: E402
import validate_contract as vc  # noqa: E402
from cloud_sender import CloudSender  # noqa: E402
from fog_service import msg_id  # noqa: E402
from model_updater import ModelUpdater  # noqa: E402
from store import Store        # noqa: E402

COMP = SRC / "fog" / "temperature_compensation" / "compensation_v3.json"
res = []


def check(ok, what):
    res.append(bool(ok)); print(f"{'PASS' if ok else 'FAIL'} {what}", flush=True)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]


class Cloud:
    """The real API in a background uvicorn server; stop() = Cloud outage."""
    def __init__(self, port):
        self.port, self.server, self.th = port, None, None

    def start(self):
        cfg = uvicorn.Config(cloud_api.app, host="127.0.0.1", port=self.port, log_level="warning")
        self.server = uvicorn.Server(cfg)
        self.th = threading.Thread(target=self.server.run, daemon=True); self.th.start()
        t0 = time.time()
        while not self.server.started and time.time() - t0 < 10:
            time.sleep(0.05)
        return self

    def stop(self):
        self.server.should_exit = True; self.th.join(10)


def api(method, route, body=None):
    req = urllib.request.Request(f"{URL}{route}", method=method, headers={"X-API-Key": KEY, "Content-Type": "application/json"},
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def wait_until(cond, timeout_s):
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        if cond(): return True
        time.sleep(0.1)
    return cond()


def telemetry(r):
    num = lambda v: None if v != v else float(v)                       # NaN -> None
    return {"schema": 1, "node": "node1", "bldg": r["bldg"], "seq": int(r["seq"]), "ts_ms": int(r["ts_ms"]),
            "fw": "edge-0.2.0", "rms_g": float(r["rms_g"]), "peak_g": float(r["peak_g"]), "crest": float(r["crest"]),
            "f_hz": float(r["f_hz"]), "t_c": num(r["t_c"]), "rh": num(r["rh"]), "crack_mm": num(r["crack_mm"]),
            "flags": int(r["flags"]), "n_win": 4, "overflow": 0}


def publish_model(reason, force=False):
    cfg = json.loads(retrain.CONFIG.read_text(encoding="utf-8"))
    cfg["estimator"]["params"].update({k: 20 for k in ("n_estimators", "max_iter") if k in cfg["estimator"]["params"]})
    (TMP / "cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
    args = ["--models-dir", os.environ["MODEL_DIR"], "--config", str(TMP / "cfg.json"), "--reason", reason]
    return retrain.main(args + (["--force"] if force else []))


try:
    cloud_sender.BACKOFF_MAX_S = 1.0                                    # short retries for the test
    PORT = free_port(); URL = f"http://127.0.0.1:{PORT}"
    cloud = Cloud(PORT).start()
    logs = []
    lg = lambda t: (logs.append(t), print("   ", t, flush=True))

    # Fog side, wired like fog_service.main()
    store = Store(TMP / "fog.sqlite")
    eng = fe.FogEngine.with_latest_model(COMP, models_dir=TMP / "fog_cache", store=store)
    sender = CloudSender(store, URL, api_key=KEY, log=lg).start()
    published = []
    upd = ModelUpdater(eng, publish=lambda t, p: published.append((t, p)), base_url=URL, api_key=KEY,
                       cache_dir=TMP / "fog_cache", buildings=sorted(eng.comp), log=lg)

    def queue(kind, bldg, m):
        store.outbox_add(kind, msg_id(kind, bldg, m, Store.now()), dict(m, bldg=bldg) if kind == "status" else m)
        sender.notify()
    eng.on_accepted = queue

    def feed(m, topic_kind="telemetry"):
        out = eng.handle(f"m2i2a/equipe21/{m.get('bldg', 'building1')}/{topic_kind}", json.dumps(m), time.time() * 1000)
        if out:
            store.outbox_add("state", f"state:{out['bldg']}:{out['ts_ms']}", out); sender.notify()
        return out

    # 1. D9: no model -> rule; publish fog-v1 -> downloaded and hot-swapped
    upd.poll()
    check(eng.model_version is None, "D9 nothing on the Cloud: the Fog keeps the median rule")
    v1 = publish_model("chain test v1")
    upd.poll()
    check(eng.model_version == v1["model_version"] == "fog-v1" and (TMP / "fog_cache" / "fog_v1.joblib").exists(),
          f"D9 fog-v1 published on the Cloud -> downloaded, sha256 checked, loaded without restart ({eng.model_version})")

    # 2. D9: Edge parameters -> cmd/model retained on every building
    cmd = {"schema": 1, "version": "edge-0.2.1", "params": {"shock_g": 0.06, "telemetry_every_n_windows": 4}}
    api("POST", "/api/modele/edge", cmd)
    upd.poll(); upd.poll()                                              # second poll must not publish again
    topics = [t for t, _ in published]
    check(topics == [f"m2i2a/equipe21/{b}/cmd/model" for b in sorted(eng.comp)]
          and all(not vc.validate("cmd_model", json.loads(p)) for _, p in published),
          f"D9 Edge parameters edge-0.2.1 published once on {len(topics)} cmd/model topics, valid contract messages")

    # 2b. D9: broker without retained messages (broker.emqx.io): an Edge that comes online gets the parameters again;
    #     a publish that fails (MQTT not connected) is not counted as done and is retried at the next poll
    n = len(published)
    upd.on_edge_online("building1", "edge-0.2.0")
    upd.on_edge_online("building1", "edge-0.2.1")                       # already up to date: not re-sent
    tries = []

    def flaky(t, p):
        tries.append(t)
        if len(tries) == 1:
            raise OSError("MQTT not connected")
    upd2 = ModelUpdater(eng, publish=flaky, base_url=URL, api_key=KEY, cache_dir=TMP / "fog_cache",
                        buildings=sorted(eng.comp), log=lg)
    upd2.poll(); first = upd2.edge_published; upd2.poll()
    check(published[n:] == [("m2i2a/equipe21/building1/cmd/model", published[0][1])] and first is None
          and upd2.edge_published == "edge-0.2.1",
          "D9 Edge online -> parameters re-sent to that building; a failed publish is retried at the next poll")

    # 3. D6: stream with a Cloud outage in the middle
    df = dio.load("v3")
    sid = df[(df.split == "test") & (df.regime != "healthy")].seq_id.iloc[0]
    rows = df[df.seq_id == sid].sort_values("ts_ms").head(90).to_dict("records")
    bldg = rows[0]["bldg"]
    st = {"schema": 1, "node": "node1", "state": "online", "fw": "edge-0.2.0", "model": "edge-0.2.1", "ts_ms": int(rows[0]["ts_ms"])}
    eng.handle(f"m2i2a/equipe21/{bldg}/status", json.dumps(st), time.time() * 1000)
    for r in rows[:30]:
        feed(telemetry(r))
    alert = {"schema": 1, "node": "node1", "bldg": bldg, "seq": 1, "ts_ms": int(rows[29]["ts_ms"]) + 1, "type": "shock",
             "value": 0.3, "threshold": 0.05, "latency_us": 800, "flags": 16}
    feed(alert, "alert")
    first_ok = wait_until(lambda: store.count("outbox", "sent = 0") == 0, 10)
    cloud.stop()                                                        # Cloud outage
    for r in rows[30:]:
        feed(telemetry(r))
    time.sleep(2)
    waiting = store.count("outbox", "sent = 0")
    check(first_ok and waiting > 0, f"D6 Cloud down: {waiting} messages wait in the Fog outbox")
    cloud = Cloud(PORT).start()                                         # Cloud back, same database
    drained = wait_until(lambda: store.count("outbox", "sent = 0") == 0, 30)
    c = api("GET", "/api/compteurs")
    fog_n = {k: store.count("outbox", f"kind = '{k}'") for k in ("telemetry", "alert", "state", "status")}
    check(drained and (c["mesures"], c["alertes"], c["etats"], c["statuts"]) ==
          (fog_n["telemetry"], fog_n["alert"], fog_n["state"], fog_n["status"]) and fog_n["telemetry"] == len(rows),
          f"D6 Cloud back: nothing lost, nothing doubled (Cloud {c['mesures']} telemetry, {c['alertes']} alert, "
          f"{c['etats']} states, {c['statuts']} status = Fog outbox {fog_n})")
    check(any("unreachable" in t for t in logs) and any("back online" in t for t in logs),
          "D6 the sender logged the outage and the return")

    # 4. model_version in the Cloud history
    hist = api("GET", f"/api/historique?bldg={bldg}&limit=1000")
    check(len(hist) == fog_n["state"] and all(h.get("model_version") == "fog-v1" for h in hist)
          and all(not vc.validate("fog_state", {k: v for k, v in h.items() if k not in ("received_ms",)}) for h in hist),
          f"D6/B6 the {len(hist)} Fog decisions in the Cloud are valid fog_state messages with model_version fog-v1")

    # 5. D9: fog-v2 -> next decisions carry it
    v2 = publish_model("chain test v2", force=True)
    upd.poll()
    df2 = df[df.seq_id == sid].sort_values("ts_ms").iloc[90:110].to_dict("records")
    outs = [feed(telemetry(r)) for r in df2]
    wait_until(lambda: store.count("outbox", "sent = 0") == 0, 10)
    last = api("GET", f"/api/historique?bldg={bldg}&limit=1")[0]
    check(eng.model_version == v2["model_version"] == "fog-v2" and last["model_version"] == "fog-v2",
          f"D9 fog-v2 published -> picked up at the next poll; the Cloud now receives decisions of {last['model_version']}")
    check(api("GET", "/api/couches")["cloud"]["fog_model_latest"] == "fog-v2" and
          [m["model_version"] for m in api("GET", "/api/modele/versions")] == ["fog-v1", "fog-v2"],
          "D7 /api/couches and /api/modele/versions show the published versions")

    # 6. D9: tampered model refused
    md = Path(os.environ["MODEL_DIR"])
    meta = json.loads((md / "metadata.json").read_text(encoding="utf-8"))
    meta.update(model_version="fog-v3", version_n=3, file="fog_v3.joblib")
    shutil.copy(md / "fog_v2.joblib", md / "fog_v3.joblib")
    (md / "fog_v3.joblib").open("ab").write(b"tampered")
    (md / "metadata.json").write_text(json.dumps(meta), encoding="utf-8")
    upd.poll()
    check(eng.model_version == "fog-v2" and upd.stats["errors"] >= 1 and any("sha256" in t for t in logs),
          "D9 a model whose sha256 differs from its metadata is refused; the Fog keeps fog-v2")
    sender.stop(); cloud.stop()
finally:
    shutil.rmtree(TMP, ignore_errors=True)

n_fail = res.count(False)
print(f"\nFOG -> CLOUD CHAIN (D6, D9): {len(res) - n_fail}/{len(res)} PASS")
sys.exit(1 if n_fail else 0)
