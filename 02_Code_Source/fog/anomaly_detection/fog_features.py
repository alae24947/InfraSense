"""Fog history features (Jalon 3 task D3, preparation part). ONE implementation, used by:
  - training and evaluation:  ia/data_preprocessing/fog_dataset.py (dataset v3 rows replayed as telemetry messages);
  - the live Fog service:     fog_engine.py (task D4), on each received telemetry.
Standard library only, so the Fog container needs nothing more for it.

Per building, on each telemetry (contract telemetry.schema.json fields), causally:
  d_hat = 1 - f_hz / f_exp(T)       relative residual of the temperature-compensated frequency (f_exp: compensation_v3.json);
                                    d_hat = 1 - f_comp / f_exp(20 degC), so it IS the compensated frequency, normalised
                                    per building: one model serves both buildings.
  d_med        median of d_hat over the last K valid windows              (the current Fog rule = d_med vs 0.02 / 0.06)
  d_mad        median absolute deviation of those K values                (how noisy the estimate is)
  d_slope_ph   least-squares slope of d_hat over the last L valid windows, per hour (damage growing?)
  t_c          temperature of this telemetry (last valid one if the DHT22 failed)
  crack_med    median crack_mm over the last K valid gauge readings
  crack_slope_ph  slope of crack_mm over the last L valid gauge readings, mm per hour
  valid_frac   share of the last K telemetries whose frequency was usable  (data quality)
Valid frequency window: same gate as fog_engine.py (no MPU / DHT / overflow / shock flag, f_hz > 0, t_c present).
Valid gauge reading: crack_mm present and flag bit 2 not set.
`ready` is True once K valid windows exist (label_rule.md 4.6: no decision before that).
"""
import statistics
from collections import defaultdict, deque

FEATURES_VERSION = "fogfeat-1"
FEATURE_NAMES = ["d_med", "d_mad", "d_slope_ph", "t_c", "crack_med", "crack_slope_ph", "valid_frac"]
CRACK_FEATURES = ["crack_med", "crack_slope_ph"]
DEFAULT_K, DEFAULT_L = 12, 36            # K: DD-4 (provisional at 10.24 s, see fog_aggregation_results_v3.md); L = 3 K [A]
FLAG_MPU, FLAG_DHT, FLAG_CRACK, FLAG_OVF, FLAG_SHOCK = 1, 2, 4, 8, 16
INVALID_MASK = FLAG_MPU | FLAG_DHT | FLAG_OVF | FLAG_SHOCK       # identical to fog_engine.INVALID_MASK
MS_PER_HOUR = 3_600_000


def feature_names(with_crack=True):
    return list(FEATURE_NAMES) if with_crack else [n for n in FEATURE_NAMES if n not in CRACK_FEATURES]


class Compensation:
    """f_exp(T) = a + b*T per building, from the compensation JSON written by fit_compensation.py."""

    def __init__(self, comp):
        self.raw = comp
        self.coef = {b: (float(c["a"]), float(c["b"])) for b, c in comp["buildings"].items()}
        self.d_surveillance = float(comp["thresholds"]["d_surveillance"])
        self.d_danger = float(comp["thresholds"]["d_danger"])

    def f_exp(self, bldg, t_c):
        a, b = self.coef[bldg]
        return a + b * t_c


def slope_per_hour(points):
    """Least-squares slope of (ts_ms, value) points, per hour; 0 with fewer than 3 points or no time spread."""
    n = len(points)
    if n < 3:
        return 0.0
    t0 = points[0][0]
    ts = [(t - t0) / MS_PER_HOUR for t, _ in points]
    vs = [v for _, v in points]
    mt, mv = sum(ts) / n, sum(vs) / n
    sxx = sum((t - mt) ** 2 for t in ts)
    if sxx == 0:
        return 0.0
    return sum((t - mt) * (v - mv) for t, v in zip(ts, vs)) / sxx


def frequency_valid(msg):
    return not (int(msg["flags"]) & INVALID_MASK) and msg["f_hz"] is not None and msg["f_hz"] > 0 and msg["t_c"] is not None


def rule_state(d_med, comp):
    """The reference model (current Fog rule, DD-4): thresholds on the median."""
    return 2 if d_med >= comp.d_danger else 1 if d_med >= comp.d_surveillance else 0


class HistoryFeatures:
    """Streaming feature builder. update(msg) after each telemetry of a building returns its feature dict."""

    def __init__(self, compensation, k=DEFAULT_K, l_slope=DEFAULT_L):
        if not isinstance(compensation, Compensation):
            compensation = Compensation(compensation)
        assert 1 <= k <= l_slope, "need 1 <= K <= L"
        self.comp, self.k, self.l = compensation, int(k), int(l_slope)
        self.reset()

    def reset(self, bldg=None):
        """Forget the history (all buildings, or one). Training calls it at each new sequence."""
        if bldg is None:
            self.freq = defaultdict(lambda: deque(maxlen=self.l))      # (ts_ms, d_hat) of valid windows
            self.crack = defaultdict(lambda: deque(maxlen=self.l))     # (ts_ms, crack_mm) of valid readings
            self.seen = defaultdict(lambda: deque(maxlen=self.k))      # frequency validity of the last K telemetries
            self.last_t = {}
        else:
            for d in (self.freq, self.crack, self.seen):
                d.pop(bldg, None)
            self.last_t.pop(bldg, None)

    def update(self, msg, valid=None):
        """msg: telemetry dict (bldg, ts_ms, t_c, crack_mm, f_hz, flags). valid overrides the flag gate (evaluation
        protocol (a) uses the ground truth). Returns the features + n_valid + ready, or None before any valid window."""
        b, ts = msg["bldg"], int(msg["ts_ms"])
        ok = frequency_valid(msg) if valid is None else bool(valid) and msg["f_hz"] > 0 and msg["t_c"] is not None
        if msg["t_c"] is not None and not (int(msg["flags"]) & FLAG_DHT):
            self.last_t[b] = float(msg["t_c"])
        if ok:
            self.freq[b].append((ts, 1.0 - float(msg["f_hz"]) / self.comp.f_exp(b, float(msg["t_c"]))))
        if msg["crack_mm"] is not None and not (int(msg["flags"]) & FLAG_CRACK):
            self.crack[b].append((ts, float(msg["crack_mm"])))
        self.seen[b].append(ok)
        hist = self.freq[b]
        if not hist:
            return None
        last_k = [d for _, d in list(hist)[-self.k:]]
        d_med = statistics.median(last_k)
        cr = self.crack[b]
        cr_k = [c for _, c in list(cr)[-self.k:]]
        return {
            "d_med": d_med,
            "d_mad": statistics.median(abs(d - d_med) for d in last_k),
            "d_slope_ph": slope_per_hour(list(hist)),
            "t_c": self.last_t.get(b, 20.0),
            "crack_med": statistics.median(cr_k) if cr_k else 0.0,
            "crack_slope_ph": slope_per_hour(list(cr)),
            "valid_frac": sum(self.seen[b]) / len(self.seen[b]),
            "n_valid": len(last_k),
            "ready": len(last_k) >= self.k,
        }

    @staticmethod
    def vector(feats, names):
        """Feature dict -> list in the model's column order (metadata.json 'features')."""
        return [float(feats[n]) for n in names]
