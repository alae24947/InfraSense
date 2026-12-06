"""Fog decision engine (no network code: unit-testable). Method = ia/evaluation/fog_aggregation_study.py, selected
on validation (decision D4): d_hat = 1 - f_hz / f_exp(T) per valid window, median of the last K valid windows,
state 2 if >= d_danger, 1 if >= d_surveillance, else 0. K = 12 is PROVISIONAL (README P12: dataset rows are 10 min
apart, live telemetry is ~10 s apart).

Valid window (label_rule.md section 3, is_flagged): no MPU error, no DHT error (T needed for compensation),
no overflow, no shock, f_hz > 0. Every message is validated against the contract first (validate_contract.py).
"""
import json
import statistics
import sys
from collections import defaultdict, deque
from pathlib import Path

SRC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SRC / "scripts"))
import validate_contract as vc  # noqa: E402

FLAG_MPU, FLAG_DHT, FLAG_CRACK, FLAG_OVF, FLAG_SHOCK = 1, 2, 4, 8, 16
INVALID_MASK = FLAG_MPU | FLAG_DHT | FLAG_OVF | FLAG_SHOCK


class FogEngine:
    def __init__(self, compensation, k=12, store=None):
        self.comp = compensation["buildings"]
        self.d1 = compensation["thresholds"]["d_surveillance"]
        self.d2 = compensation["thresholds"]["d_danger"]
        self.k = k
        self.store = store
        self.win = defaultdict(lambda: deque(maxlen=k))       # bldg -> last K valid (d_hat, f_hz, f_comp_20C)
        self.last_seq = {}
        self.state = {}
        self.stats = defaultdict(int)

    @classmethod
    def from_file(cls, path, **kw):
        return cls(json.loads(Path(path).read_text(encoding="utf-8")), **kw)

    def f_exp(self, bldg, t_c):
        c = self.comp[bldg]
        return c["a"] + c["b"] * t_c

    def handle(self, topic, payload, now_ms):
        """Returns a fog/state message (dict) to publish, or None."""
        kind, bldg = vc.kind_from_topic(topic)
        raw = payload.decode("utf-8", "replace") if isinstance(payload, (bytes, bytearray)) else payload
        if kind is None:
            return self._reject(topic, "unknown topic", raw)
        if kind in ("fog_state", "cmd_model") or raw == "":
            return None                                         # our own output / retained clear
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            return self._reject(topic, "not JSON", raw)
        errs = vc.validate(kind, msg, bldg)
        if errs:
            return self._reject(topic, errs[0], raw)
        self.stats[kind] += 1
        if kind == "status":
            self.store and self.store.status(bldg, msg)
            return None
        key = (bldg, msg["node"], kind)
        if key in self.last_seq and msg["seq"] == self.last_seq[key]:
            self.stats["duplicate"] += 1                       # QoS 1 redelivery: store once
            return None
        self.last_seq[key] = msg["seq"]
        if kind == "alert":
            self.store and self.store.alert(bldg, msg)
            return None
        return self._telemetry(bldg, msg, now_ms)

    def _reject(self, topic, reason, raw):
        self.stats["rejected"] += 1
        self.store and self.store.reject(topic, reason, raw)
        return None

    def _telemetry(self, bldg, m, now_ms):
        valid = not (m["flags"] & INVALID_MASK) and m["f_hz"] > 0 and m["t_c"] is not None
        d_hat = None
        if valid:
            fe = self.f_exp(bldg, m["t_c"])
            d_hat = 1.0 - m["f_hz"] / fe
            self.win[bldg].append((d_hat, m["f_hz"], m["f_hz"] * self.f_exp(bldg, 20.0) / fe))
        else:
            self.stats["flagged"] += 1
        self.store and self.store.telemetry(bldg, m, valid, d_hat)
        w = self.win[bldg]
        if not w:
            return None
        d_med = statistics.median(x[0] for x in w)
        state = 2 if d_med >= self.d2 else 1 if d_med >= self.d1 else 0
        out = {"schema": 1, "bldg": bldg, "ts_ms": int(now_ms), "state": state,
               "f_med_hz": round(statistics.median(x[1] for x in w), 4),
               "f_comp_hz": round(statistics.median(x[2] for x in w), 4),
               "resid_rel": round(d_med, 5), "n_valid": len(w), "method": f"median_K{self.k}"}
        self.state[bldg] = state
        self.store and self.store.fog_state(out)
        return out
