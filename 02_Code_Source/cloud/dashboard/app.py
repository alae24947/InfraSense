"""InfraSense dashboard (D7, Kenza). Streamlit.
Order requested by Sabrina: 1 status header, 2 alerts, 3 history (f_comp_hz + state), 4 model versions per layer.
Data: MQTT as viewer21 (read-only ACL) for fog/state, status, alert; Cloud API for /health and the latest message.
Env: CLOUD_API_URL, CLOUD_API_KEY, MQTT_HOST, MQTT_PORT, VIEWER_USER, VIEWER_PASSWORD, DASH_REFRESH_S.
"""
import json
import os
import threading
import time
from collections import deque

import pandas as pd
import requests
import streamlit as st

API = os.getenv("CLOUD_API_URL", "http://cloud:8000")
KEY = os.getenv("CLOUD_API_KEY", "")
MQTT_HOST = os.getenv("MQTT_HOST", "mosquitto")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
REFRESH = int(os.getenv("DASH_REFRESH_S", "5"))
PREFIX = "m2i2a/equipe21/"
NAMES = {0: "Normal", 1: "Surveillance", 2: "Danger"}
COLORS = {0: "#2e7d32", 1: "#ef6c00", 2: "#c62828"}

st.set_page_config(page_title="InfraSense Team 21", layout="wide")


@st.cache_resource
def mqtt_store():
    """One MQTT client per server process; messages go into thread-safe deques."""
    import paho.mqtt.client as mqtt
    s = {"states": deque(maxlen=3000), "alerts": deque(maxlen=200), "status": {}, "connected": False, "lock": threading.Lock()}

    def on_connect(c, _u, _f, rc, _p=None):
        s["connected"] = (rc == 0)
        c.subscribe(PREFIX + "+/#", qos=1)

    def on_disconnect(*_a):
        s["connected"] = False

    def on_message(_c, _u, msg):
        parts = msg.topic[len(PREFIX):].split("/", 1)
        if len(parts) < 2 or not msg.payload:
            return
        bldg, kind = parts
        try:
            m = json.loads(msg.payload)
        except ValueError:
            return
        with s["lock"]:
            if kind == "fog/state":
                s["states"].append({**m, "bldg": bldg, "rx": time.time()})
            elif kind == "alert":
                s["alerts"].append({**m, "bldg": bldg})
            elif kind == "status":
                s["status"][bldg] = {**m, "rx": time.time()}

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"equipe21-dash-{os.getpid()}")
    c.username_pw_set(os.getenv("VIEWER_USER", "viewer21"), os.getenv("VIEWER_PASSWORD", ""))
    c.on_connect, c.on_disconnect, c.on_message = on_connect, on_disconnect, on_message
    c.reconnect_delay_set(1, 30)
    try:
        c.connect_async(MQTT_HOST, MQTT_PORT, keepalive=30)
        c.loop_start()
    except OSError:
        pass
    return s


def api_get(path):
    try:
        r = requests.get(API + path, headers={"X-API-Key": KEY}, timeout=3)
        return r.status_code, r
    except requests.RequestException:
        return None, None


def ts(ms):
    return pd.to_datetime(ms, unit="ms", utc=True).tz_convert("Africa/Algiers").strftime("%H:%M:%S")


S = mqtt_store()
with S["lock"]:
    states = list(S["states"])
    alerts = list(S["alerts"])
    status = dict(S["status"])
df = pd.DataFrame(states)

st.title("InfraSense: Team 21 monitoring")

# ---------------------------------------------------------------- 1. status header
st.subheader("1. Building state")
cols = st.columns(2)
for col, b in zip(cols, ("building1", "building2")):
    with col:
        d = df[df.bldg == b] if len(df) else df
        if len(d):
            last = d.iloc[-1]
            st.markdown(f"### {b}")
            st.markdown(f"<div style='padding:12px;border-radius:8px;background:{COLORS[int(last.state)]};color:white;"
                        f"font-size:1.6em;text-align:center'>{NAMES[int(last.state)]}</div>", unsafe_allow_html=True)
            st.caption(f"last decision {ts(last.ts_ms)} · f_comp {last.get('f_comp_hz')} Hz · n_valid {last.n_valid} · {last.get('method', '')}")
        else:
            st.markdown(f"### {b}")
            st.info("no decision received yet")
        s = status.get(b)
        if s:
            st.write("Edge node:", "🟢 online" if s.get("state") == "online" else "🔴 offline")
        else:
            st.write("Edge node: unknown")

# ---------------------------------------------------------------- 2. alerts
st.subheader("2. Latest alerts")
if alerts:
    a = pd.DataFrame(alerts).iloc[::-1].head(30)
    a["time"] = a.ts_ms.map(ts)
    st.dataframe(a[["time", "bldg", "type", "value", "threshold"]], use_container_width=True, hide_index=True)
else:
    st.info("no alert yet")

# ---------------------------------------------------------------- 3. history
st.subheader("3. History")
if len(df):
    b = st.selectbox("Building", sorted(df.bldg.unique()), key="hist_b")
    h = df[df.bldg == b].copy()
    h["time"] = pd.to_datetime(h.ts_ms, unit="ms", utc=True)
    h = h.set_index("time")
    st.line_chart(h[["f_comp_hz", "f_med_hz"]].astype(float))
    st.caption("State over time (0 Normal, 1 Surveillance, 2 Danger)")
    st.area_chart(h[["state"]].astype(int), height=120)
else:
    st.info("no history yet")

# ---------------------------------------------------------------- 4. layers and model versions
st.subheader("4. Layers and model versions")
code, r = api_get("/health")
cloud_ok = code == 200
fog_age = (time.time() - df.rx.iloc[-1]) if len(df) else None
fog_ok = fog_age is not None and fog_age < 60
edge_model = next((s.get("model") for s in status.values() if s.get("model")), "?")
edge_fw = next((s.get("fw") for s in status.values() if s.get("fw")), "?")
fog_model = (df.model_version.dropna().iloc[-1] if len(df) and "model_version" in df and df.model_version.notna().any() else "median rule")
mc, _r = api_get("/api/modele/latest")
cloud_model = _r.headers.get("X-Model-Version", "?") if mc == 200 else "none published"
c1, c2, c3, c4 = st.columns(4)
c1.metric("MQTT (viewer21)", "connected" if S["connected"] else "disconnected")
c2.metric("Edge", f"fw {edge_fw}", f"model {edge_model}", delta_color="off")
c3.metric("Fog", "active" if fog_ok else "silent", f"model {fog_model}", delta_color="off")
c4.metric("Cloud API", "up" if cloud_ok else "down", f"model {cloud_model}", delta_color="off")

st.caption(f"refresh every {REFRESH} s")
time.sleep(REFRESH)
st.rerun()