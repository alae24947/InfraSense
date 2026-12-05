import os
import time

import pandas as pd
import requests
import streamlit as st

API = os.getenv("CLOUD_URL", "http://cloud-api:8000").rstrip("/")
NAMES = {0: "Normal", 1: "Surveillance", 2: "Danger"}

st.set_page_config(page_title="InfraSense", layout="wide")
st.title("InfraSense: Edge → Fog → Cloud")
refresh = st.sidebar.slider("Refresh (s)", 2, 30, 5)
limit = st.sidebar.slider("Rows loaded", 100, 2000, 500, 100)


def get(path, **params):
    try:
        r = requests.get(f"{API}{path}", params=params, timeout=5)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        st.error(f"Cloud API unreachable: {e}")
        return []


state = get("/api/state")
if state:
    for col, s in zip(st.columns(len(state)), state):
        agg = s.get("agg")
        col.metric(s["bldg"], NAMES.get(s.get("state"), "?"),
                   f"aggregated damage = {agg:.4f}" if agg is not None else "no valid window yet")
else:
    st.info("Waiting for data...")

rows = get("/api/mesures", limit=limit)
if rows:
    df = pd.DataFrame(rows)
    df["time"] = pd.to_datetime(df["ts_ms"], unit="ms")
    if "valid" in df:
        v = df[df["valid"].fillna(False).astype(bool)]
        if not v.empty:
            st.subheader("Aggregated damage estimate (Fog)")
            st.line_chart(v.pivot_table(index="time", columns="bldg", values="agg"))
            st.subheader("Measured frequency f_hz (valid windows)")
            st.line_chart(v.pivot_table(index="time", columns="bldg", values="f_hz"))
    alerts = df[df["kind"] == "alert"] if "kind" in df else pd.DataFrame()
    st.subheader("Edge alerts")
    if alerts.empty:
        st.write("No alert.")
    else:
        keep = [c for c in ("time", "bldg", "event", "peak_g", "crack_mm", "flags", "score") if c in alerts]
        st.dataframe(alerts[keep].tail(50).iloc[::-1], use_container_width=True)

time.sleep(refresh)
st.rerun()