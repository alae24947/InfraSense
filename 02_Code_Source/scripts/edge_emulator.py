"""Edge node emulator (Python): same vibration injection (README P13) + the shared features.py, contract messages.
Used to test the broker, ACL and the Fog without Wokwi. Messages carry flag bit 5 (synthetic).

  python 02_Code_Source/scripts/edge_emulator.py --local -n 30 --interval 0.2 --d-ramp 0:0.10   # Docker broker (.env)
  python 02_Code_Source/scripts/edge_emulator.py --host broker.emqx.io -n 5                        # option A, no creds
Library use: windows(), telemetry_stream() for unit tests (no network).
"""
import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC / "ia" / "data_preprocessing"))
import features as F  # noqa: E402

FS, N = 100, 256
F0, ALPHA, TREF, A_RMS, NOISE = 6.84, -0.10, 20.0, 0.004, 0.0028   # = edge/config.h (building1) [A]
F0_BLDG = {"building1": F0, "building2": 9.09}   # healthy f at 20 C per building (compensation_v3.json f20_hz) [A]


def f_sim(t_c, d, f0=F0):
    return f0 * (1 + ALPHA / 100 * (t_c - TREF)) * (1 - d)


def window(rng, t_c, d, phase=0.0, shock_g=0.0, n_win=1, f0=F0):
    """n_win consecutive windows of one continuous injection (contract v3 telemetry); a shock goes in the last window."""
    n = N * n_win
    t = np.arange(n) / FS
    x = A_RMS * math.sqrt(2) * np.sin(2 * np.pi * f_sim(t_c, d, f0) * t + phase) + rng.normal(0, NOISE, n)
    if shock_g:
        x[n - N // 2:] += shock_g                          # accelX slider step = shock path
    return x


N_WIN = 4                                                    # params.json telemetry_every_n_windows
FW = "edge-0.2.0"                                            # = edge/config.h FW_VERSION (contract v3)


def telemetry_stream(n, d_from=0.0, d_to=0.0, t_c=20.0, shock_at=(), seed=1, node="node1", bldg="building1", dht_error_at=()):
    rng = np.random.default_rng(seed)
    f0 = F0_BLDG.get(bldg, F0)                               # building2 is not building1: own healthy frequency
    for i in range(n):
        d = d_from + (d_to - d_from) * (i / max(n - 1, 1))
        T = t_c + rng.normal(0, 0.2)
        shock = 0.3 if i in shock_at else 0.0
        x = window(rng, T, d, rng.uniform(0, 2 * np.pi), shock, N_WIN, f0)
        f = F.telemetry_features(x)                          # contract v3: last-window rms/peak/crest, averaged f_hz
        win_f = [F.features(x[j * N:(j + 1) * N]) for j in range(N_WIN)]
        any_shock = any(w["peak_g"] >= 0.05 for w in win_f)
        # B3/P6 bit7: OR over windows (f_hz = 0 non-degenerate), or averaged f_hz = 0 non-degenerate
        peak_oor = (f["f_hz"] == 0.0 and f["crest"] != 0.0) or any(w["crest"] != 0.0 and w["f_hz"] == 0.0 for w in win_f)
        flags = 32 | (16 if any_shock else 0) | (2 if i in dht_error_at else 0) | (128 if peak_oor else 0)   # OR over the windows
        crest = round(f["crest"], 6)
        yield {"schema": 1, "node": node, "bldg": bldg, "seq": i, "ts_ms": int(time.time() * 1000), "fw": FW,
               "rms_g": float(f"{f['rms_g']:.7g}"), "peak_g": float(f"{f['peak_g']:.7g}"), "crest": crest,
               "f_hz": round(f["f_hz"], 4), "t_c": None if i in dht_error_at else round(T, 2),
               "rh": None if i in dht_error_at else 55.0, "crack_mm": 0.4, "flags": flags, "n_win": N_WIN, "overflow": 0,
               "sim": {"f_sim_hz": round(f_sim(T, d, f0), 4), "d": round(d, 4), "a_rms_g": A_RMS}}


def load_env():
    env = {}
    p = SRC / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1); env[k.strip()] = v.strip()
    env.update({k: v for k, v in os.environ.items() if k in env})
    return env


def main():
    import paho.mqtt.client as mqtt
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost"); ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--local", action="store_true", help="use EDGE_USER/EDGE_PASSWORD from 02_Code_Source/.env")
    ap.add_argument("-n", type=int, default=20); ap.add_argument("--interval", type=float, default=10.24)
    ap.add_argument("--d-ramp", default="0:0", help="d_from:d_to (damage, 0..0.15)")
    ap.add_argument("--shock-at", default="", help="comma-separated telemetry indexes with a 0.3 g shock (+ QoS 1 alert)")
    ap.add_argument("--bldg", default="building1")
    a = ap.parse_args()
    d0, d1 = map(float, a.d_ramp.split(":"))
    shocks = {int(s) for s in a.shock_at.split(",") if s}
    pre = f"m2i2a/equipe21/{a.bldg}/"
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"equipe21-emu-{os.getpid()}")
    if a.local:
        e = load_env(); c.username_pw_set(e["EDGE_USER"], e["EDGE_PASSWORD"])
    c.will_set(pre + "status", json.dumps({"schema": 1, "node": "node1", "state": "offline"}), qos=1, retain=True)
    c.connect(a.host, a.port, keepalive=10); c.loop_start()
    online = {"schema": 1, "node": "node1", "state": "online", "fw": FW, "model": FW, "ts_ms": int(time.time() * 1000)}
    c.publish(pre + "status", json.dumps(online), qos=1, retain=True)   # = firmware: model starts at FW_VERSION
    aseq = 0
    for m in telemetry_stream(a.n, d0, d1, shock_at=shocks, bldg=a.bldg):
        c.publish(pre + "telemetry", json.dumps(m), qos=0)
        if m["flags"] & 16:
            al = {"schema": 1, "node": "node1", "bldg": a.bldg, "seq": aseq, "ts_ms": m["ts_ms"], "type": "shock",
                  "value": m["peak_g"], "threshold": 0.05, "latency_us": 0, "flags": m["flags"],
                  "trigger": "rule"}   # the emulator has no forest: its 0.3 g shock comes from the rule only
            info = c.publish(pre + "alert", json.dumps(al), qos=1); info.wait_for_publish(5)
            print(f"[ALERT q1] seq={aseq} ok={int(info.is_published())}"); aseq += 1
        print(f"[TEL] seq={m['seq']} f_hz={m['f_hz']} d={m['sim']['d']} flags={m['flags']}")
        time.sleep(a.interval)
    c.publish(pre + "status", json.dumps({"schema": 1, "node": "node1", "state": "offline"}), qos=1, retain=True).wait_for_publish(5)
    c.loop_stop(); c.disconnect()


if __name__ == "__main__":
    main()
