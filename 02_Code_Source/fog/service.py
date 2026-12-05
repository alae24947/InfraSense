"""InfraSense Fog service.
MQTT in (telemetry + alert from Edge) -> temperature compensation -> d_hat = 1 - f_hz / f_exp(T)
-> causal aggregation over the last K valid windows -> state 0/1/2 (thresholds 0.02 / 0.06)
-> MQTT out (retained) + REST to Cloud with a bounded buffer if the Cloud is down.
Same method as 02_Code_Source/ia/evaluation/fog_aggregation_study.py (frequency path, protocol (a)).
"""
import json
import logging
import os
import threading
import time
from collections import deque

import numpy as np
import pandas as pd
import paho.mqtt.client as mqtt
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("fog")

PREFIX = os.getenv("TEAM_PREFIX", "m2i2a/equipe21")
HOST, PORT = os.getenv("MQTT_HOST", "mosquitto"), int(os.getenv("MQTT_PORT", "1883"))
USER, PWD = os.environ["MQTT_FOG_USER"], os.environ["MQTT_FOG_PASSWORD"]
CLOUD_URL = os.getenv("CLOUD_URL", "http://cloud-api:8000").rstrip("/")
API_KEY = os.getenv("CLOUD_API_KEY", "")
DATASET = os.getenv("DATASET_PATH", "/data/dataset_v2.csv")
AGG_KIND, K = os.getenv("FOG_AGG_KIND", "median"), int(os.getenv("FOG_AGG_K", "12"))
CONFIRM = int(os.getenv("FOG_CONFIRM", "1"))
GAP_MS = float(os.getenv("FOG_GAP_MIN", "30")) * 60_000
D1, D2 = float(os.getenv("FOG_D_SURVEILLANCE", "0.02")), float(os.getenv("FOG_D_DANGER", "0.06"))
PEAK_FAULT_G = float(os.getenv("FOG_PEAK_FAULT_G", "0.5"))   # shocks stay < 0.30 g in the dataset; spikes are 1-2 g
FAULT_MASK = 0b1110                                          # flag bits 1 (MPU), 2 (crack range), 3 (outlier)
assert AGG_KIND in ("single", "mean", "median"), AGG_KIND


def fit_compensation(path):
    """f_exp(T) = a + b*T per building, TRAIN rows only, state 0, not flagged, f_hz > 0, one 3-MAD pass."""
    df = pd.read_csv(path, keep_default_na=False, na_values=[""])
    tr = df[(df.split == "train") & (df.state_label == 0) & (df.fault_type == "none")
            & (df.shock_label == 0) & (df.f_hz > 0)]
    fit = {}
    for b, g in tr.groupby("bldg"):
        t, f = g.t_c.to_numpy(), g.f_hz.to_numpy()
        r = f - np.polyval(np.polyfit(t, f, 1), t)
        med = np.median(r)
        mad = np.median(np.abs(r - med))
        keep = np.abs(r - med) <= 3 * 1.4826 * mad
        fit[b] = np.polyfit(t[keep], f[keep], 1)
        log.info("compensation %s: f_exp = %.4f %+.5f*T (n=%d)", b, fit[b][1], fit[b][0], keep.sum())
    if not fit:
        raise SystemExit(f"no training rows found in {path}")
    return fit


def state_of(a):
    return 2 if a >= D2 else 1 if a >= D1 else 0


class Tracker:
    def __init__(self):
        self.hist, self.last_ts = deque(maxlen=K), None
        self.state, self.cand, self.cnt = 0, 0, 0

    def propose(self, p):                       # hysteresis, same as the study's confirm()
        if p == self.state:
            self.cand, self.cnt = self.state, 0
        elif p == self.cand:
            self.cnt += 1
        else:
            self.cand, self.cnt = p, 1
        if self.cand != self.state and self.cnt >= CONFIRM:
            self.state = self.cand


def aggregate(vals):
    a = np.asarray(vals, dtype=float)
    return float(a[-1] if AGG_KIND == "single" else a.mean() if AGG_KIND == "mean" else np.median(a))


FIT = fit_compensation(DATASET)
trackers, seen = {}, deque(maxlen=512)
buf = deque(maxlen=int(os.getenv("FOG_BUFFER_MAX", "10000")))     # outage buffer towards the Cloud


def handle(client, topic, d, kind):
    b = d.get("bldg") or topic.split("/")[-2]
    key = (b, d.get("node"), d.get("seq"), kind)
    if key in seen:                                                # QoS 1 duplicate
        return
    seen.append(key)
    tr = trackers.setdefault(b, Tracker())
    ts = int(d.get("ts_ms", 0))
    if tr.last_ts is not None and abs(ts - tr.last_ts) > GAP_MS:
        tr.hist.clear()                                            # new sequence / clock jump
    tr.last_ts = ts

    f = float(d.get("f_hz") or 0.0)
    flagged = (bool(d.get("shock")) or (int(d.get("flags", 0)) & FAULT_MASK) != 0
               or f <= 0.0 or float(d.get("crest") or 0.0) == 0.0
               or float(d.get("peak_g") or 0.0) >= PEAK_FAULT_G)
    fit = FIT.get(b)
    f_exp = d_hat = agg = None
    if fit is not None and not flagged:
        f_exp = float(np.polyval(fit, float(d["t_c"])))
        d_hat = 1.0 - f / f_exp
        tr.hist.append(d_hat)
        agg = aggregate(tr.hist)
        tr.propose(state_of(agg))
    elif fit is None:
        log.warning("no compensation fit for building %s", b)

    out = dict(bldg=b, node=d.get("node"), seq=d.get("seq"), ts_ms=ts, kind=kind, event=d.get("event"),
               f_hz=f, f_exp_hz=f_exp, d_hat=d_hat, agg=agg, state=tr.state, n_hist=len(tr.hist),
               valid=bool(fit is not None and not flagged), agg_kind=AGG_KIND, agg_k=K)
    client.publish(f"{PREFIX}/fog/{b}/state", json.dumps(out), qos=1, retain=True)
    buf.append({**d, **out})


def sender():
    s, delay = requests.Session(), 1
    headers = {"X-API-Key": API_KEY} if API_KEY else {}
    while True:
        if not buf:
            time.sleep(0.2)
            continue
        item = buf[0]
        try:
            r = s.post(f"{CLOUD_URL}/api/mesures", json=item, headers=headers, timeout=5)
            if 400 <= r.status_code < 500 and r.status_code != 429:
                log.error("Cloud rejected a record (%s): %s", r.status_code, r.text[:200])
            else:
                r.raise_for_status()
            if buf and buf[0] is item:
                buf.popleft()
            delay = 1
        except Exception as e:                                     # Cloud down: keep buffering, back off
            log.warning("Cloud unreachable (%s), %d buffered, retry in %ds", e, len(buf), delay)
            time.sleep(delay)
            delay = min(delay * 2, 30)


def on_connect(c, u, flags, rc, props):
    log.info("MQTT connected: %s", rc)
    c.subscribe([(f"{PREFIX}/+/telemetry", 0), (f"{PREFIX}/+/alert", 1), (f"{PREFIX}/+/status", 1)])


def on_message(c, u, msg):
    try:
        text = msg.payload.decode()
        if msg.topic.endswith("/status"):
            log.info("%s = %s", msg.topic, text)
            return
        handle(c, msg.topic, json.loads(text), "alert" if msg.topic.endswith("/alert") else "telemetry")
    except Exception:
        log.exception("bad message on %s", msg.topic)


if __name__ == "__main__":
    threading.Thread(target=sender, daemon=True).start()
    cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="fog21-service")
    cli.username_pw_set(USER, PWD)
    cli.on_connect, cli.on_message = on_connect, on_message
    cli.reconnect_delay_set(1, 30)
    cli.connect_async(HOST, PORT)
    cli.loop_forever(retry_first_connection=True)