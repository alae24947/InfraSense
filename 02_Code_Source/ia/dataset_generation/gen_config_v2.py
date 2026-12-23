"""Generator parameters for dataset v2. Same tags as gen_config.py: [A] assumption, [S] sourced, [C] contract.

v2 = v1 window/temperature/shock physics UNCHANGED (inherited below), plus a stratified experimental design:
  1. Every fault type appears in every split (balanced pool of fault episodes per split).
  2. Decoupled crack-gauge scenarios appear in every split in fixed proportions:
       - 'no_crack_gauge' crack sequences: frequency drops (d > 0) but the gauge does not see the crack opening;
       - 'benign_crack' healthy sequences: the gauge opens like a damage ramp but the structure is intact (d = 0).
  3. Crack gauge full scale = 5 mm (provisional, see CRACK_RANGE_MM).
gen_config.py (v1) is NOT modified: v1 stays byte-reproducible.
"""
from gen_config import *          # noqa: F401,F403  v1 physics (window model, temperature, shocks, thresholds, columns)
import gen_config as _V1

DATASET_VERSION = "v2"
SEED = 2027

# Sequences per building per split. val/test get 4 crack sequences (v1: 2) so that every split holds
# both a normal and a 'no_crack_gauge' crack sequence per building with the same 25 % proportion as train.
SPLIT_SEQS = {
    "train": {"healthy": 48, "shock": 12, "sensor_fault": 12, "crack_progression": 12},
    "val":   {"healthy": 10, "shock": 3,  "sensor_fault": 3,  "crack_progression": 4},
    "test":  {"healthy": 10, "shock": 3,  "sensor_fault": 3,  "crack_progression": 4},
}

# Decoupled scenarios: EXACT counts per building per split (no random draw -> guaranteed in every split).
# Prevalence is equal across splits (train/val/test: 25 % of crack sequences, 20 % of healthy sequences).
VARIANTS = {
    "crack_progression": {"no_crack_gauge": {"train": 3, "val": 1, "test": 1}},
    "healthy":           {"benign_crack":   {"train": 10, "val": 2, "test": 2}},
}
# 'benign_crack' [A]: non-structural opening (plaster, moisture, settlement of a finish) that looks like damage on
# the gauge: base + B*(i/(n-1))**CRACK_SHAPE, B drawn in the same range as the damage term 5 mm * dmax.
BENIGN_CRACK_MM = (CRACK_PER_DAMAGE_MM * CRACK_DMAX_RANGE[0], CRACK_PER_DAMAGE_MM * CRACK_DMAX_RANGE[1])
DECOUPLED_THERMAL_PROB = 0.0      # v1's random thermal-only scheme is replaced by 'benign_crack' (not used in v2)
DECOUPLED_NO_CRACK_PROB = 0.0     # v1's random scheme replaced by the exact 'no_crack_gauge' counts

# Sensor faults: exactly FAULT_EPISODES_PER_SEQ non-overlapping episodes per fault sequence; episode types are dealt
# from a pool that holds every type equally often within each split (train 72 episodes = 12/type; val, test 18 = 3/type).
FAULT_EPISODES_PER_SEQ = 3
FAULT_EPISODE_LEN = (5, 12)
FAULT_TYPES = {                   # type: (sensor, unused probability kept for interface compatibility)
    "stuck": ("mpu6050", 1.0), "dropout": ("mpu6050", 1.0), "spike": ("mpu6050", 1.0),
    "drift": ("crack", 1.0), "crack_oor": ("crack", 1.0), "crack_stuck": ("crack", 1.0),
}

# Crack gauge full scale [A, provisional]. The only device-side value known to the team is the firmware mapping
# ADC 0..4095 -> 0.0..5.0 mm reported by the firmware role (config.h in the repo is still empty; the project lead's contract has a
# TODO). 12 mm in v1 was v0 heritage with no source. Non-fault readings stay below ~1.8 mm, so this value only sets
# the out-of-range rails of 'crack_oor' and the clipping of 'drift'. Change it here if the contract fixes another value.
CRACK_RANGE_MM = (0.0, 5.0)

# Extra checks for v2 (generator stops if one fails)
MIN_FAULT_ROWS_PER_TYPE_VAL_TEST = 15      # every fault type, every split
MIN_FAULT_EPISODES_PER_TYPE_VAL_TEST = 3
MIN_VARIANT_SEQS_PER_SPLIT = 2             # each variant, both buildings together

# Safety: v2 must not silently change the v1 physics it inherits.
for _k in ("FS_HZ", "WINDOW", "ZETA", "SIGNAL_RMS_G", "MPU_NOISE_RMS_G", "D_SURVEILLANCE", "D_DANGER",
           "CONTRACT_COLUMNS", "EDGE_FEATURES", "MODEL_INPUT_COLUMNS", "FORBIDDEN_INPUTS", "BUILDINGS"):
    assert globals()[_k] == getattr(_V1, _k), f"gen_config_v2 must not change {_k}"
