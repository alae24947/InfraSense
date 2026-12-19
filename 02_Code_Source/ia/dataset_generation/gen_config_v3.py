"""Generator parameters for dataset v3 (Jalon 3 task B1). Same tags: [A] assumption, [S] sourced, [C] contract.

v3 = v2 design (stratified splits, balanced fault pool, benign_crack / no_crack_gauge variants, 0-5 mm gauge) and v1
window physics, UNCHANGED, with ONE new thing: a row is ONE TELEMETRY MESSAGE (README P12), not one window every 10 min.
  - A telemetry covers telemetry_every_n_windows = 4 consecutive 256-sample windows = 10.24 s [C params.json].
  - Rows inside a sequence are consecutive telemetries, 10 240 ms apart (v2: 600 000 ms).
  - Columns = the telemetry message fields (contract telemetry.schema.json) + the v2 labels.
  - `flags` is what the Edge firmware would send for that telemetry (edge_logic.h / firmware.ino rules).
gen_config.py and gen_config_v2.py are NOT modified: v1 and v2 stay byte-reproducible.
"""
from gen_config_v2 import *          # noqa: F401,F403  v2 design + v1 physics
import gen_config_v2 as _V2

DATASET_VERSION = "v3"
SEED = 2027

# ---------------------------------------------------------------- one row = one telemetry
TELEMETRY_EVERY_N_WINDOWS = 4                                  # [C] params.json, edge/config.h; checked at run time
ROW_MS = WINDOW * TELEMETRY_EVERY_N_WINDOWS * 1000 // FS_HZ   # 10 240 ms
# Sequences are contiguous bursts of telemetries. [A] long enough for the Fog history (K = 12 median, slope over
# 36 windows) to fill several times; crack sequences are ACCELERATED (real damage grows over weeks): 360 telemetries
# = 61 min, so the damage ramp and the Fog delay are measured at the live cadence. Other sequences: 180 = 31 min.
ROWS_PER_SEQ = {"healthy": 180, "shock": 180, "sensor_fault": 180, "crack_progression": 360}

# Content of rms_g / peak_g / crest / f_hz in a row. Contract v3, decided 14 Dec 2026 (decisions.md, params.json):
#   avg4 (default): rms_g/peak_g/crest of the last window; f_hz from the MEAN of the 4 Hann magnitude spectra of the
#          non-degenerate windows, then the contract peak search + log-parabola (features.py telemetry_features,
#          firmware SpectrumAcc). Magnitude averaging is [A].
#   last : f_hz of the LAST window only (contract v2), kept for comparison (dataset_v3_last.csv).
# Both modes use the same random draws, so the two files differ ONLY in f_hz (paired comparison).
SPECTRA_MODES = ("avg4", "last")
SPECTRA_DEFAULT = "avg4"

# Shocks and spikes are injected in the LAST window of a telemetry [A]: a shock lasts < 1 window (tau 0.25 s), and the
# row's rms/peak/crest come from the last window, so shock_label always describes the features in the row. A shock in
# windows 1-3 is not simulated (on the device it would still set flag bit 4 through the OR of the window flags).
# Sensor fault episodes cover whole telemetries (all 4 windows).
FAULT_EPISODE_LEN = (5, 12)          # [A] rows, as v2: 51 s to 2 min of a faulty sensor

# ---------------------------------------------------------------- device flags (contract common.schema.json)
FLAG_MPU_ERR, FLAG_DHT_ERR, FLAG_CRACK_ERR, FLAG_OVERFLOW, FLAG_SHOCK, FLAG_SYNTHETIC, FLAG_NO_CLOCK = 1, 2, 4, 8, 16, 32, 64
<<<<<<< HEAD
=======
FLAG_PEAK_OOR = 128                  # [C] B3/P6: dominant peak outside [1,20] Hz -> f_hz = 0
>>>>>>> origin/main
SHOCK_G_RULE = 0.05                  # [C] edge/config.h SHOCK_G_DEFAULT: flag bit 4 if peak_g >= 0.05 g (no MPU error)
CRACK_RAIL_ADC, ADC_MAX = 4, 4095    # [C] edge/config.h CRACK_RAIL_ADC: ADC within 4 counts of a rail -> flag bit 2
# Fault -> flag mapping [A], following firmware.ino:
# Telemetry flags = OR over the 4 windows (contract v3; shocks and spikes are only injected in the last window).
#   dropout (I2C failure)    -> bit 0 (the firmware repeats the last good sample, the window is flat)
#   crack_oor (gauge at rail)-> bit 2 (computed from the reading, so a healthy reading at a rail is flagged too)
#   stuck, spike, drift, crack_stuck -> no flag: the device cannot see them (the Fog must)
# Never set: bit 1 (no DHT error simulated), bit 3 (no overflow), bit 5 (real deployment, not the Wokwi injection),
# bit 6 (clock synced). n_win = 4, overflow = 0, schema = 1, node = node1, fw are constants: not stored as columns.

# ---------------------------------------------------------------- variant for the compensation sensitivity test (P23)
# Masonry towers often show the frequency RISING with temperature (README P23). --alpha-pos flips the sign of both
# building slopes, everything else (seed, design) unchanged.
ALPHA_POS_BUILDINGS = {b: {**v, "slope_pct_per_degC": -v["slope_pct_per_degC"]} for b, v in BUILDINGS.items()}

# ---------------------------------------------------------------- columns
CONTRACT_COLUMNS = [
    "seq_id", "bldg", "seq", "ts_ms", "t_c", "rh", "crack_mm",
    "rms_g", "peak_g", "crest", "f_hz", "flags",
    "f_healthy_hz", "regime", "fault_type", "fault_sensor",
    "shock_label", "state_label", "split", "d_true",
]
COLUMNS = list(CONTRACT_COLUMNS)
TELEMETRY_FIELDS = ["bldg", "seq", "ts_ms", "t_c", "rh", "crack_mm", "rms_g", "peak_g", "crest", "f_hz", "flags"]
FORBIDDEN_INPUTS = _V2.FORBIDDEN_INPUTS + ["seq"]     # message counter: an id, not a measurement
# flags is neither a default input nor forbidden: the device sends it, the Fog uses it to gate windows.

# ---------------------------------------------------------------- checks (generator stops if one fails)
MIN_ROWS_PER_SPLIT = 1000            # Jalon 3 plan, task B1
MIN_EVENTS_PER_CLASS_VAL_TEST = 30
# Temperature extrapolation tolerance [A]. v1/v2 (8 h sequences) require val/test inside the train range. v3 sequences
# last 31-61 min, so train samples fewer night minima: 4 test rows lie 0.27 degC below the train minimum (seed 2027).
# A gap below the DHT22 accuracy (+/-0.5 degC, AOSONG DHT22 datasheet [S]) cannot matter to a linear compensation.
# The generator still stops beyond it, and prints the rows that extrapolate.
T_EXTRAPOLATION_TOL_C = 0.5

# Safety: v3 must not silently change the physics and design it inherits.
for _k in ("FS_HZ", "WINDOW", "ZETA", "SIGNAL_RMS_G", "MPU_NOISE_RMS_G", "D_SURVEILLANCE", "D_DANGER", "EDGE_FEATURES",
           "MODEL_INPUT_COLUMNS", "BUILDINGS", "SPLIT_SEQS", "VARIANTS", "FAULT_TYPES", "FAULT_EPISODES_PER_SEQ",
           "CRACK_RANGE_MM", "SHOCK_WEAK", "SHOCK_STRONG", "SHOCK_ROW_PROB", "DISTURBANCE_PROB"):
    assert globals()[_k] == getattr(_V2, _k), f"gen_config_v3 must not change {_k}"
assert FAULT_EPISODE_LEN == _V2.FAULT_EPISODE_LEN
