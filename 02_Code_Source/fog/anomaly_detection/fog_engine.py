"""Fog decision engine (no network code: unit-testable).

Two ways to decide the structural state, per building:
  - rule (default, and the fallback): d_hat = 1 - f_hz / f_exp(T) per valid window, median of the last K valid windows,
    state 2 if >= d_danger, 1 if >= d_surveillance, else 0 (ia/evaluation/fog_aggregation_study.py, DD-4);
  - model (Jalon 3 task D4): the state model chosen on validation in D3 (ia/training/select_fog_model.py,
    published by retrain.py in MODELS_DIR). Its features come from fog_features.HistoryFeatures, built with the
    model's OWN compensation, K and L (metadata.json), so the Fog computes exactly what the model was trained on.
    Until K valid windows exist (warm-up, label_rule 4.6) the rule decides; method says which one decided:
    "model:fog-vN" or "median_K12 (model warm-up)".
K = 12 telemetries (2 min at 10.24 s) is confirmed on dataset v3 (one row = one telemetry): select_fog_model.py
compared K = 6, 12, 24 on validation (D4 recalibration, results_fog_state_v3_val.md).
Hot reload of a new model version without restart: set_model() is the entry point (D4).

Start-up warm-up (team decision, 21 Dec): no decision is published for a building until it has K valid windows
(K = 12, about 2 min). Before, the median of 1, 2 ... windows decided, so one bad window at start-up could raise
Danger. Meanwhile handle() returns None (the previous retained fog/state stays on the broker) and warming(bldg)
gives the progress. Shock alerts do not depend on this: the Edge sends them at once on <bldg>/alert.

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
sys.path.insert(0, str(Path(__file__).resolve().parent))
import validate_contract as vc  # noqa: E402
import fog_model_io as fmio     # noqa: E402  model format fog-model-1 (D3/D8)

FLAG_MPU, FLAG_DHT, FLAG_CRACK, FLAG_OVF, FLAG_SHOCK = 1, 2, 4, 8, 16
INVALID_MASK = FLAG_MPU | FLAG_DHT | FLAG_OVF | FLAG_SHOCK


class FogEngine:
    def __init__(self, compensation, k=12, store=None, model=None, model_meta=None):
        self.comp = compensation["buildings"]
        self.d1 = compensation["thresholds"]["d_surveillance"]
        self.d2 = compensation["thresholds"]["d_danger"]
        self.k = k
        self.store = store
        self.win = defaultdict(lambda: deque(maxlen=k))       # bldg -> last K valid (d_hat, f_hz, f_comp_20C)
        self.last_seq = {}
        self.state = {}
        self.stats = defaultdict(int)
        self.model = self.model_meta = self.features = None
        self.on_accepted = None      # D6: callback(kind, bldg, msg) for each accepted Edge message (Cloud outbox)
        if model is not None:
            self.set_model(model, model_meta)

    @classmethod
    def from_file(cls, path, **kw):
        return cls(json.loads(Path(path).read_text(encoding="utf-8")), **kw)

    def set_model(self, model, meta):
        """Decide with a trained state model from now on (meta = its metadata.json, fog-model-1). The feature history
        starts again from this message (warm-up with the rule until K valid windows), because a new version may use
        another compensation, K or L. set_model(None, None) goes back to the rule."""
        self.model, self.model_meta = model, meta
        self.features = fmio.feature_builder(meta) if model is not None else None
        self.stats["model_loads"] += 1

    @classmethod
    def with_latest_model(cls, comp_path, models_dir=None, **kw):
        """Engine with the latest published model of models_dir (MODELS_DIR by default); the rule if none exists."""
        eng = cls.from_file(comp_path, **kw)
        try:
            eng.set_model(*fmio.load(models_dir or fmio.MODELS_DIR))
        except FileNotFoundError:
            pass
        return eng

    @property
    def model_version(self):
        return self.model_meta["model_version"] if self.model is not None else None

    def warming(self, bldg):
        """(valid windows so far, K) while a building is warming up, else None."""
        n = len(self.win[bldg]) if bldg in self.win else 0
        return (n, self.k) if n < self.k else None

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
            self.on_accepted and self.on_accepted(kind, bldg, msg)
            return None
        key = (bldg, msg["node"], kind)
        if key in self.last_seq and msg["seq"] == self.last_seq[key]:
            self.stats["duplicate"] += 1                       # QoS 1 redelivery: store once
            return None
        self.last_seq[key] = msg["seq"]
        self.on_accepted and self.on_accepted(kind, bldg, msg)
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
        feats = self.features.update(dict(m, bldg=bldg)) if self.model is not None else None
        w = self.win[bldg]
        if len(w) < self.k:                                    # warm-up: not enough valid windows to decide
            self.stats["warming_up"] += 1
            return None
        d_med = statistics.median(x[0] for x in w)
        state = 2 if d_med >= self.d2 else 1 if d_med >= self.d1 else 0
        method = f"median_K{self.k}"
        if self.model is not None:
            s_model = fmio.predict_state(self.model, self.model_meta, feats)
            if s_model is None:
                method += " (model warm-up)"
            else:
                state, method = s_model, f"model:{self.model_version}"
                self.stats["model_decisions"] += 1
        out = {"schema": 1, "bldg": bldg, "ts_ms": int(now_ms), "state": state,
               "f_med_hz": round(statistics.median(x[1] for x in w), 4),
               "f_comp_hz": round(statistics.median(x[2] for x in w), 4),
               "resid_rel": round(d_med, 5), "n_valid": len(w), "method": method,
               "model_version": self.model_version}   # None if no model is loaded
        self.state[bldg] = state
        self.store and self.store.fog_state(out)
        return out


def check_model_version(eng, models_dir) -> bool:
    """Hot reload (D4): if metadata.json of models_dir names another version than the loaded one, load it
    (sha256 and feature version checked by fmio.load) and return True; else False. Called every 60 s by the service."""
    latest = fmio.latest_metadata(models_dir)   # reads metadata.json
    if latest is None or eng.model_version == latest["model_version"]:
        return False
    eng.set_model(*fmio.load(models_dir))
    return True
