"""Unit test of the Fog engine (no network): emulated Edge telemetry -> decisions. Exit 0 = all PASS.
Usage: python 02_Code_Source/scripts/test_fog_engine.py
"""
import json
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SRC / "fog" / "anomaly_detection"), str(SRC / "fog" / "storage"), str(SRC / "scripts")]
from fog_engine import FogEngine  # noqa: E402
from store import Store  # noqa: E402
from edge_emulator import telemetry_stream  # noqa: E402
import validate_contract as vc  # noqa: E402

COMP = SRC / "fog" / "temperature_compensation" / "compensation_v2.json"
T = "m2i2a/equipe21/building1/"
res = []


def check(ok, what):
    res.append(ok); print(f"{'PASS' if ok else 'FAIL'} {what}")


def run(stream, k=12):
    st = Store(":memory:"); e = FogEngine.from_file(COMP, k=k, store=st); outs = []
    for m in stream:
        o = e.handle(T + "telemetry", json.dumps(m), 0)
        if o:
            outs.append(o)
    return e, st, outs


# 1 healthy at several temperatures: never leaves Normal
for tc in (10.0, 20.0, 30.0):
    e, st, outs = run(telemetry_stream(60, 0.0, 0.0, t_c=tc, seed=int(tc)))
    worst = max(o["resid_rel"] for o in outs[12:])
    check(all(o["state"] == 0 for o in outs[12:]), f"healthy at {tc:.0f} degC stays Normal after warm-up (max d_med {worst:.4f})")
# 2 damage ramp 0 -> 0.12: Normal -> Surveillance -> Danger, in order
e, st, outs = run(telemetry_stream(120, 0.0, 0.12, seed=4))
seq = [o["state"] for o in outs]
first = {s: seq.index(s) for s in (1, 2) if s in seq}
check(seq[0] == 0 and 1 in first and 2 in first and first[1] < first[2], f"damage ramp: 0 -> 1 at msg {first.get(1)} -> 2 at msg {first.get(2)}")
check(seq == sorted(seq), "no state flapping back on a monotone ramp (median K=12)")
# 3 flagged windows (shock, DHT error) do not enter the median
e, st, outs = run(telemetry_stream(40, 0.0, 0.0, shock_at=set(range(5, 40, 3)), dht_error_at={7, 8}, seed=5))
check(e.stats["flagged"] >= 12 and all(o["state"] == 0 for o in outs), f"{e.stats['flagged']} flagged windows ignored, state stays Normal")
check(st.count("telemetry", "valid=0") == e.stats["flagged"], "flagged windows stored with valid=0")
# 4 validation: bad messages rejected and stored with a reason, duplicates dropped, own topics ignored
st = Store(":memory:"); e = FogEngine.from_file(COMP, store=st)
good = next(telemetry_stream(1))
e.handle(T + "telemetry", json.dumps(good), 0); e.handle(T + "telemetry", json.dumps(good), 0)
bad = dict(good, crest=99.0)
e.handle(T + "telemetry", json.dumps(bad), 0); e.handle(T + "telemetry", "hack", 0)
e.handle("m2i2a/equipe21/building2/telemetry", json.dumps(good), 0)
e.handle(T + "cmd/model", '{"x":1}', 0); e.handle(T + "fog/state", "{}", 0)
check(e.stats["duplicate"] == 1 and st.count("telemetry") == 1, "QoS duplicate (same seq) stored once")
check(st.count("reject") == 3 and e.stats["rejected"] == 3, "3 invalid messages rejected and logged (crest, not JSON, bldg/topic mismatch)")
# 5 every decision validates against fog_state schema
e, st, outs = run(telemetry_stream(30, 0.0, 0.1, seed=6))
errs = [x for o in outs for x in vc.validate("fog_state", o)]
check(not errs and len(outs) == 30 - 11, f"{len(outs)} fog/state messages valid against the contract (30 telemetries, first decision at the 12th)")
# 6 start-up warm-up (team decision 21 Dec): no decision before K = 12 valid windows; one bad window at start-up
#   (f 25 % low, d_hat ~ 0.25) used to publish Danger at once; now the median of 12 windows sees through it
stream = list(telemetry_stream(20, 0.0, 0.0, seed=7))
stream[0] = dict(stream[0], f_hz=round(stream[0]["f_hz"] * 0.75, 4))
e = FogEngine.from_file(COMP, k=12)
got = [e.handle(T + "telemetry", json.dumps(m), 0) for m in stream]
first = next(i for i, o in enumerate(got) if o)
check(first == 11 and e.stats["warming_up"] == 11 and all(o["state"] == 0 for o in got if o),
      f"warm-up: no decision before 12 valid windows (first at msg {first}); one bad start-up window raises no Danger")
# 7 Jalon 3 option B alerts: the Edge alarm is rule OR model, the alert says which ("trigger"). The Fog accepts and
#   stores rule / model / both and an alert of an older firmware (no trigger); it rejects a trigger on a non-shock
#   alert and a rule trigger below the threshold (contract alert.schema.json + validate_contract.semantic).
st = Store(":memory:"); e = FogEngine.from_file(COMP, store=st)
base = {"schema": 1, "node": "node1", "bldg": "building1", "ts_ms": 1797975519860, "type": "shock", "threshold": 0.06,
        "latency_us": 30286, "flags": 52}
good_alerts = [dict(base, seq=0, value=0.04126859, trigger="model"), dict(base, seq=1, value=0.2504195, trigger="rule"),
               dict(base, seq=2, value=0.16, trigger="both"), dict(base, seq=3, value=0.16)]
bad_alerts = [dict(base, seq=4, type="test", value=0, threshold=0, trigger="model"),
              dict(base, seq=5, value=0.04, trigger="rule")]
for a in good_alerts + bad_alerts:
    e.handle(T + "alert", json.dumps(a), 0)
stored = [json.loads(r[0])["trigger"] if "trigger" in json.loads(r[0]) else None
          for r in st.db.execute("SELECT raw FROM alert ORDER BY id")]
check(e.stats["alert"] == 4 and stored == ["model", "rule", "both", None],
      f"option B alerts accepted and stored with their trigger: {stored}")
check(e.stats["rejected"] == 2 and st.count("reject") == 2,
      "trigger on a test alert and rule trigger below the threshold rejected")
print(f"\nFOG ENGINE: {sum(res)}/{len(res)} PASS")
sys.exit(0 if all(res) else 1)
