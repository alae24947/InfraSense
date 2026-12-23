"""InfraSense dashboard (D7). Streamlit.
Agreed order: 1 status header, 2 alerts, 3 history (f_comp_hz + state), 4 model versions per layer.
Data: MQTT as viewer21 (read-only ACL) for the live fog/state, status, alert; Cloud API for /health, the models, and
the stored history and alerts (GET /api/historique, /api/alertes), so a dashboard restart loses nothing.
Env: CLOUD_API_URL, CLOUD_API_KEY, MQTT_HOST, MQTT_PORT, VIEWER_USER, VIEWER_PASSWORD, DASH_REFRESH_S.
"""
import json
import os
import threading
import time
from collections import deque

import altair as alt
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
TZ = "Africa/Algiers"
BLDGS = ("building1", "building2")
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
                # merge: an 'offline' status (Last Will) has no fw/model, keep the last known ones
                s["status"][bldg] = {**s["status"].get(bldg, {}), **m, "rx": time.time()}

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
    return pd.to_datetime(ms, unit="ms", utc=True).tz_convert(TZ).strftime("%H:%M:%S")


def local_time(ms_series):
    """Epoch ms -> local wall-clock time (tz-naive, so the charts show the same times as the cards and alerts)."""
    return pd.to_datetime(ms_series, unit="ms", utc=True).dt.tz_convert(TZ).dt.tz_localize(None)


def api_rows(path):
    code, r = api_get(path)
    return r.json() if code == 200 else None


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
# Live decisions come by MQTT; after a dashboard restart, until the next decision, the card shows the last decision
# stored in the Cloud (GET /api/etat) and says so, instead of a "warming up" that the Fog is not in.
stored_etat = {r.get("bldg"): r.get("etat") for r in (api_rows("/api/etat") or []) if isinstance(r, dict) and r.get("etat")}
for col, b in zip(cols, BLDGS):
    with col:
        d = df[df.bldg == b] if len(df) else df
        last, src = (d.iloc[-1].to_dict(), "live") if len(d) else (stored_etat.get(b), "stored")
        st.markdown(f"### {b}")
        if last:
            st.markdown(f"<div style='padding:12px;border-radius:8px;background:{COLORS[int(last['state'])]};color:white;"
                        f"font-size:1.6em;text-align:center'>{NAMES[int(last['state'])]}</div>", unsafe_allow_html=True)
            day = pd.to_datetime(last["ts_ms"], unit="ms", utc=True).tz_convert(TZ).strftime("%d/%m ")
            st.caption(("" if src == "live" else "last decision stored in the Cloud (no live decision since the dashboard started) · ")
                       + f"last decision {'' if src == 'live' else day}{ts(last['ts_ms'])} · f_comp {last.get('f_comp_hz')} Hz · "
                       f"n_valid {last.get('n_valid')} · {last.get('method', '')}")
        else:
            st.info("warming up: the Fog decides after 12 valid measurements (about 2 min)")
        s = status.get(b)
        if s:
            st.write("Edge node:", "🟢 online" if s.get("state") == "online" else "🔴 offline")
        else:
            st.write("Edge node: unknown")

# ---------------------------------------------------------------- 2. alerts
st.subheader("2. Latest alerts")
stored = api_rows("/api/alertes?limit=200")            # Cloud copy first: survives a dashboard restart
if stored or alerts:
    a = pd.DataFrame((stored or []) + alerts)
    a = a.drop_duplicates(subset=["bldg", "seq", "ts_ms"]).sort_values("ts_ms", ascending=False).head(30)  # QoS 1 / both sources
    a["time"] = a.ts_ms.map(ts)
    # Jalon 3 option B: Edge alarm = rule OR model; "trigger" says which fired. A shock alert without it comes from a
    # firmware before option B, where only the rule existed.
    trig = a["trigger"] if "trigger" in a else pd.Series([None] * len(a), index=a.index)
    a["detector"] = [t if isinstance(t, str) else ("rule" if k == "shock" else "") for t, k in zip(trig, a.type)]
    st.dataframe(a[["time", "bldg", "type", "detector", "value", "threshold"]], use_container_width=True, hide_index=True)
    st.caption("detector: which Edge detector raised the shock alarm. rule = peak_g ≥ threshold, "
               "model = the embedded forest (value may be under the threshold), both = the two.")
else:
    st.info("no alert yet")

# ---------------------------------------------------------------- 3. history
st.subheader("3. History")
b = st.selectbox("Building", BLDGS, key="hist_b")
rows = api_rows(f"/api/historique?bldg={b}&limit=500")   # stored Fog decisions (Cloud); live MQTT if the API is down
h = pd.DataFrame(rows) if rows else (df[df.bldg == b].copy() if len(df) else pd.DataFrame())
if len(h):
    h = h.sort_values("ts_ms")
    h["time"] = local_time(h.ts_ms)
    h["state_name"] = h.state.astype(int).map(NAMES)
    # A gap of more than 2 min between two decisions (Fog stopped, no run) starts a new segment: the lines are not
    # drawn across it, so a pause never looks like a slow change of frequency or state.
    h["segment"] = (h.ts_ms.diff() > 120_000).cumsum()
    f = h.melt(id_vars=["time", "segment"], value_vars=["f_comp_hz", "f_med_hz"], var_name="series", value_name="Hz")
    st.altair_chart(alt.Chart(f).mark_line(strokeWidth=2).encode(
        x=alt.X("time:T", title=None, axis=alt.Axis(format="%H:%M")),
        y=alt.Y("Hz:Q", scale=alt.Scale(zero=False), title="frequency (Hz)"),
        color=alt.Color("series:N", title=None, legend=alt.Legend(orient="top")), detail="segment:N",
        tooltip=[alt.Tooltip("time:T", format="%H:%M:%S"), "series:N", alt.Tooltip("Hz:Q", format=".4f")]),
        use_container_width=True)
    st.caption("State over time (a state jumps, it does not slide: step chart). A gap of more than 2 min without "
               "decision breaks the lines.")
    st.altair_chart(alt.Chart(h).mark_line(interpolate="step-after", strokeWidth=2, color="#c62828").encode(
        x=alt.X("time:T", title=None, axis=alt.Axis(format="%H:%M")),
        y=alt.Y("state:Q", scale=alt.Scale(domain=[0, 2]), title=None,
                axis=alt.Axis(values=[0, 1, 2], labelExpr="datum.value == 0 ? 'Normal' : datum.value == 1 ? 'Surveillance' : 'Danger'")),
        detail="segment:N",
        tooltip=[alt.Tooltip("time:T", format="%H:%M:%S"), alt.Tooltip("state_name:N", title="state")]),
        use_container_width=True)
else:
    st.info("no history yet")

# ---------------------------------------------------------------- 4. layers and model versions
st.subheader("4. Layers and model versions")
code, r = api_get("/health")
cloud_ok = code == 200
fog_age = (time.time() - df.rx.iloc[-1]) if len(df) else None
fog_ok = fog_age is not None and fog_age < 60
couches = api_rows("/api/couches") or {}
seen = sorted(status.values(), key=lambda s: s.get("rx", 0), reverse=True)   # most recent Edge first
edge_model = next((s.get("model") for s in seen if s.get("model")), None)
edge_fw = next((s.get("fw") for s in seen if s.get("fw")), None)
for e in couches.get("edge", []):                     # after a dashboard restart: last versions known by the Cloud
    edge_model, edge_fw = edge_model or e.get("model"), edge_fw or e.get("fw")
edge_model, edge_fw = edge_model or "?", edge_fw or "?"
fog_model = (df.model_version.dropna().iloc[-1] if len(df) and "model_version" in df and df.model_version.notna().any()
             else couches.get("fog", {}).get("model_version") or "median rule")   # Cloud's view until a live decision
fog_ok = fog_ok or bool(couches.get("fog", {}).get("active"))                    # same 60 s window, measured by the Cloud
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