"""All generator parameters in ONE place. Every value is tagged:
  [A] assumption (not sourced)   [S] sourced (put the citation next to it)   [C] contract (from params.json)
Change a value here, never inside generate_v1.py. Update 04_Donnees/dataset_documentation/README.md when you do.
"""
SEED = 2027                              # one seed, one command
FS_HZ, WINDOW = 100, 256                 # [C] checked against contract/params.json at run time
ROW_SPACING_MIN = 10                     # [A] one 2.56 s window kept every 10 min (documented subsampling)

BUILDINGS = {                            # [A] f0 and slope are assumptions until ALA-2 gives a source
    "building1": {"f0_hz": 6.84, "slope_pct_per_degC": -0.10},
    "building2": {"f0_hz": 9.10, "slope_pct_per_degC": -0.12},
}
T_REF_C = 20.0                           # f_healthy(T) = f0 * (1 + slope/100 * (T - T_REF_C)), linear above 0 degC

# Temperature [A] & Relative Humidity [A]: seasonal + daily + per-sequence offset + noise (Algiers-like)
T_MEAN, T_SEASON, T_DAILY = 19.5, 6.0, 2.5
T_SEASON_PHASE_DAY, T_DAILY_PHASE_H = 110, 9
T_SEQ_OFFSET_STD, T_NOISE_STD = 1.0, 0.3
RH_BASE, RH_NOISE_STD = 55.0, 2.0        # rh = 55 - (t_c - 20) + noise (inversely correlated with t_c, NOT an input)
START_DATE = "2026-01-01"
TIMELINE_DAYS = 365

# Structure: ONE timeline per building; blocks in time order train | gap | val | gap | test
SPLIT_SEQS = {                           # sequences PER BUILDING per split -> 84/18/18 = 70/15/15
    "train": {"healthy": 48, "shock": 12, "sensor_fault": 12, "crack_progression": 12},
    "val":   {"healthy": 10, "shock": 3,  "sensor_fault": 3,  "crack_progression": 2},
    "test":  {"healthy": 10, "shock": 3,  "sensor_fault": 3,  "crack_progression": 2},
}
BLOCK_FRACTIONS = {"train": 0.70, "val": 0.15, "test": 0.15}
BLOCK_GAP_DAYS = 3                       # layout gap between blocks
MIN_GAP_DAYS = 2                         # check: real gap between last row of one split and first of the next
ROWS_PER_SEQ = {"healthy": 48, "shock": 48, "sensor_fault": 48, "crack_progression": 120}   # 48 rows = 8 h ; crack 120 rows = 20 h (accelerated)

# Structural state from the NOISE-FREE damage fraction d = 1 - f_damaged / f_healthy(T)
D_SURVEILLANCE, D_DANGER = 0.02, 0.06    # [A] to be agreed with the modelling role (ALA-6); tune on validation only
CRACK_DMAX_RANGE = (0.07, 0.12)          # [A] final damage of a crack sequence
CRACK_SHAPE = 1.5                        # [A] d_i = dmax * (i/(n-1))**shape  (accelerating)

# Raw window model [A]
ZETA = 0.015                             # damping ratio 1-2 %
SIGNAL_RMS_G, SIGNAL_RMS_LOGSTD = 0.004, 0.25
MPU_NOISE_RMS_G = 0.0028                 # [A] ~ 400 ug/sqrt(Hz) * sqrt(50 Hz): VERIFY on MPU6050 datasheet
DISTURBANCE_PROB, DISTURBANCE_GAIN = 0.05, 3.0   # wind/traffic/door: broadband burst, label stays Normal

# Shock [A]
SHOCK_ROW_PROB = 0.35                    # in shock sequences
SHOCK_IN_CRACK_PROB = 0.03
SHOCK_WEAK = (0.03, 0.08)                # overlaps the 0.05 g Edge rule on purpose
SHOCK_STRONG = (0.08, 0.30)
SHOCK_WEAK_FRACTION, SHOCK_TAU_S = 0.5, 0.25

# Crack gauge [A]: crack_mm = base + 5*d + thermal + drift + noise (NOT sourced, v0 heritage)
CRACK_BASE_MEAN, CRACK_BASE_STD = 0.30, 0.06
CRACK_PER_DAMAGE_MM = 5.0
CRACK_NOISE_MM, CRACK_DRIFT_MM, CRACK_THERMAL_MM_PER_C = 0.03, 0.002, 0.005
CRACK_RANGE_MM = (0.0, 12.0)             # [A] potentiometer range, to confirm with the firmware role
# Decoupled sequences (README G9): benign thermal crack motion without d>0, and damage without crack opening
DECOUPLED_THERMAL_PROB = 0.10            # fraction of healthy sequences with strong thermal crack cycle (d=0)
DECOUPLED_THERMAL_MM_PER_C = 0.05
DECOUPLED_NO_CRACK_PROB = 0.20           # fraction of crack sequences where d>0 occurs away from the crack gauge

# Sensor faults [A]: episodes inside fault sequences
FAULT_EPISODES, FAULT_EPISODE_LEN = (2, 3), (5, 12)
FAULT_TYPES = {                          # type: (sensor, probability)
    "stuck": ("mpu6050", 0.18), "dropout": ("mpu6050", 0.12), "spike": ("mpu6050", 0.20),
    "drift": ("crack", 0.15), "crack_oor": ("crack", 0.15), "crack_stuck": ("crack", 0.20),
}
SPIKE_G = (1.0, 2.0)
CRACK_FAULT_DRIFT_STEP_MM = 0.15         # [A] per-row in-range sensor drift during a "drift" fault episode

# Automatic checks (generator STOPS if one fails) - proposals to agree with the modelling role
MIN_ROWS_VAL_TEST = 18
MIN_CRACK_SEQ_VAL_TEST = 3               # across both buildings
MIN_EVENTS_PER_CLASS_VAL_TEST = 30       # rows per state / shock / fault class

CONTRACT_COLUMNS = [
    "seq_id", "bldg", "ts_ms", "t_c", "rh", "crack_mm",
    "rms_g", "peak_g", "crest", "f_hz", "f_healthy_hz",
    "regime", "fault_type", "fault_sensor",
    "shock_label", "state_label", "split", "d_true",
]
COLUMNS = list(CONTRACT_COLUMNS)
EDGE_FEATURES = ["rms_g", "peak_g", "crest", "f_hz"]     # fixed order (contract): firmware, generator, training
MODEL_INPUT_COLUMNS = ["t_c", "crack_mm"] + EDGE_FEATURES  # README §1b / G10: ablation compares with/without crack_mm
# Labels / answer keys: NEVER model inputs (fault_type, fault_sensor are labels only, not in the device JSON)
FORBIDDEN_INPUTS = [
    "seq_id", "bldg", "ts_ms", "rh", "f_healthy_hz",
    "regime", "fault_type", "fault_sensor",
    "shock_label", "state_label", "split", "d_true",
]