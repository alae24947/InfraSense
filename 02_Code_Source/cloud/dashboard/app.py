"""InfraSense dashboard (D7). Streamlit app reading the Cloud API (or built-in sample data).

Order follows Sabrina's plan: 1 status header, 2 alerts, 3 history (f_comp_hz + state bands), 4 layers/model versions.
Env (all optional):
  DASH_SOURCE      api | sample   (default api; falls back to sample if the API is unreachable)
  CLOUD_API_URL    default http://cloud:8000
  CLOUD_API_KEY    sent as header X-API-Key
  ROUTE_ETAT       /api/etat        GET ?bldg=      -> fog_state object (fog_state.schema.json) [+ model_version]
  ROUTE_HISTORY    /api/historique  GET ?bldg=&limit= -> list of fog_state objects, oldest first   (PROPOSAL: confirm with Kaouther)
  ROUTE_ALERTS     /api/alertes     GET ?bldg=&limit= -> list of alert messages (alert.schema.json)
  ROUTE_STATUS     /api/statuts     GET               -> list of {bldg?, node, state, ts_ms} (status.schema.json)
"""
import os, time
import altair as alt
import pandas as pd
import requests
import streamlit as st

URL = os.environ.get("CLOUD_API_URL", "http://cloud:8000").rstrip("/")
KEY = os.environ.get("CLOUD_API_KEY", "")
SOURCE = os.environ.get("DASH_SOURCE", "api")
R = {k: os.environ.get(f"ROUTE_{k}", d) for k, d in
     dict(ETAT="/api/etat", HISTORY="/api/historique", ALERTS="/api/alertes", STATUS="/api/statuts").items()}
BLDGS = ["building1", "building2"]
STATE = {0: ("Normal", "#2e9e5b"), 1: ("Surveillance", "#e8a317"), 2: ("Danger", "#d6342c")}
FOG_ALIVE_S = 120            # Fog considered active if its last decision is younger than this


# ---------------------------------------------------------------- data access
def _get(route, **params):
    r = requests.get(URL + route, params={k: v for k, v in params.items() if v is not None},
                     headers={"X-API-Key": KEY}, timeout=4)
    r.raise_for_status()
    j = r.json()
    return j.get("items", j) if isinstance(j, dict) and "items" in j else j


def sample(bldg):
    """Deterministic fake data shaped like the contract, so the dashboard works before B4/D6 are ready."""
    import numpy as np
    rng = np.random.default_rng(1 if bldg == "building1" else 2)
    f0, n, now = (6.84 if bldg == "building1" else 9.10), 200, int(time.time() * 1000)
    ts = now - (n - 1 - np.arange(n)) * 10240
    d = np.clip((np.arange(n) - 110) / 90, 0, 1) ** 1.5 * (0.09 if bldg == "building1" else 0.0)
    f = f0 * (1 - d) + rng.normal(0, 0.02, n)
    st_ = [2 if x >= .06 else 1 if x >= .02 else 0 for x in d]
    hist = [dict(schema=1, bldg=bldg, ts_ms=int(t), state=s, f_comp_hz=round(float(v), 4), f_med_hz=round(float(v), 4),
                 n_valid=12, method="model", model_version="fog-v1") for t, s, v in zip(ts, st_, f)]
    alerts = [dict(schema=1, node="node1", bldg=bldg, seq=100 + i, ts_ms=now - i * 900_000, type="shock",
                   value=round(0.06 + .03 * i, 3), threshold=0.05, flags=0) for i in range(3)] if bldg == "building1" else []
    return dict(etat=hist[-1], history=hist, alerts=alerts,
                status=[dict(schema=1, node="node1", bldg=bldg, state="online", ts_ms=now, fw="edge-0.2.0")])


@st.cache_data(ttl=5, show_spinner=False)
def load(bldg, source, limit):
    if source == "sample":
        return sample(bldg), "sample"
    try:
        _get("/health")
        d = dict(etat=_get(R["ETAT"], bldg=bldg), history=_get(R["HISTORY"], bldg=bldg, limit=limit),
                 alerts=_get(R["ALERTS"], bldg=bldg, limit=50), status=[])
        try: d["status"] = _get(R["STATUS"])
        except Exception: pass                       # route not available yet: Edge status shown as unknown
        return d, "api"
    except Exception as e:
        return dict(sample(bldg), _error=str(e)), "sample (API unreachable)"


def fmt_ts(ms): return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ms / 1000)) if ms else "-"


# ---------------------------------------------------------------- page
st.set_page_config(page_title="InfraSense", layout="wide")
st.title("InfraSense: structural health monitoring")
with st.sidebar:
    source = st.radio("Data source", ["api", "sample"], index=0 if SOURCE == "api" else 1)
    limit = st.slider("History length (decisions)", 50, 1000, 300, 50)
    bldg = st.selectbox("Building (detail)", BLDGS)
    if st.button("Refresh now"): st.cache_data.clear()
    st.caption(f"API: {URL}")

# 1) status header: one card per building
st.subheader("1. Current state")
cols, data_by = st.columns(len(BLDGS)), {}
for c, b in zip(cols, BLDGS):
    d, src = load(b, source, limit); data_by[b] = d
    e = d["etat"] or {}
    name, color = STATE.get(e.get("state"), ("No data", "#888"))
    edge = next((s for s in d["status"] if s.get("bldg", b) == b), None)
    edge_txt = "unknown" if edge is None else edge["state"]
    c.markdown(f"<div style='border-left:8px solid {color};padding:6px 12px'>"
               f"<b>{b}</b><br><span style='font-size:1.6em;color:{color}'>{name}</span><br>"
               f"last decision: {fmt_ts(e.get('ts_ms'))}<br>Edge node: <b>{edge_txt}</b></div>", unsafe_allow_html=True)
if src != "api": st.warning(f"Showing {src} data." + (f" ({data_by[bldg].get('_error')})" if data_by[bldg].get("_error") else ""))

d = data_by[bldg]
# 2) alerts
st.subheader(f"2. Latest alerts ({bldg})")
al = pd.DataFrame(d["alerts"])
if al.empty: st.info("No alert.")
else:
    al["time"] = al["ts_ms"].map(fmt_ts)
    st.dataframe(al.sort_values("ts_ms", ascending=False)[["time", "bldg", "type", "value", "threshold"]],
                 hide_index=True)

# 3) history: compensated frequency + state bands
st.subheader(f"3. History ({bldg})")
h = pd.DataFrame(d["history"])
if h.empty: st.info("No history yet.")
else:
    h["time"] = pd.to_datetime(h["ts_ms"], unit="ms")
    h["state_name"] = h["state"].map(lambda s: STATE[s][0])
    h["end"] = h["time"].shift(-1).fillna(h["time"] + pd.Timedelta(seconds=10.24))
    dom = [v[0] for v in STATE.values()]; rng = [v[1] for v in STATE.values()]
    sc = alt.Scale(domain=dom, range=rng)
    y = alt.Y("f_comp_hz:Q", scale=alt.Scale(zero=False), title="f_comp_hz (Hz)")
    line = alt.Chart(h).mark_line(color="#1f4e79").encode(x=alt.X("time:T", title=None), y=y)
    bands = alt.Chart(h).mark_rect(opacity=.9).encode(x="time:T", x2="end:T", color=alt.Color("state_name:N", scale=sc, title="State"))
    st.altair_chart(line.properties(height=260) & bands.properties(height=24))

# 4) layers and model versions
st.subheader("4. Layers")
e = d["etat"] or {}
fog_age = (time.time() * 1000 - e["ts_ms"]) / 1000 if e.get("ts_ms") else None
edge = next((s for s in d["status"] if s.get("bldg", bldg) == bldg), None)
l = pd.DataFrame([
    dict(layer="Edge (ESP32)", status=edge["state"] if edge else "unknown", version=(edge or {}).get("fw") or (edge or {}).get("model", "-")),
    dict(layer="Fog", status="active" if fog_age is not None and fog_age < FOG_ALIVE_S else "no recent decision",
         version=e.get("model_version", "-") + (f" ({e['method']})" if e.get("method") else "")),
    dict(layer="Cloud API", status="reachable" if source == "api" and "_error" not in d else "unreachable / sample", version="-"),
])
st.dataframe(l, hide_index=True)
