// Host replay of the Edge shock model over test_data.h (D2 proof, no Wokwi needed).
// Same code and same output format as the firmware REPLAY_MODE (edge/firmware.ino, task proc), so the PC log and the
// Wokwi serial log can be compared line by line (scripts/check_replay_parity.py):
//   model: edge_model_predict on {rms_g, peak_g, crest, f_hz} against shock_label (the forest is a shock detector;
//          sensor-fault rows are scored against shock_label, contract README). A fault row predicted as a shock is a
//          real mismatch, reported as KNOWN-FP (row 18, also in ia/training/results_edge_v2_test.md: 59/60), not hidden.
//   alarm: the Jalon 3 option B decision, rule (peak_g >= SHOCK_G_DEFAULT) OR model (edge_logic.h shock_decision).
// Exit 0 = every mismatch is a fault-row false positive (the known case); any other mismatch = exit 1.
#include <cstdio>
#include "config.h"
#include "edge_logic.h"
#include "model_edge.h"
#include "test_data.h"

int main() {
  int match = 0, known_fp = 0, other = 0, a_tp = 0, a_fp = 0, a_fn = 0;
  std::printf("[REPLAY] begin n=%d model=%s\n", TEST_DATA_N, EDGE_MODEL_VERSION);
  for (int i = 0; i < TEST_DATA_N; i++) {
    const test_row_t& r = TEST_DATA[i];
    const float x[EDGE_MODEL_N_FEATURES] = {r.rms_g, r.peak_g, r.crest, r.f_hz};
    const int pred = edge_model_predict(x);
    const int expect = (r.shock_label != 0) ? EDGE_MODEL_SHOCK : EDGE_MODEL_NORMAL; // edge model: shock only
    const bool rule = shock_rule(r.peak_g, SHOCK_G_DEFAULT);
    const uint8_t trig = shock_decision(features_finite(x), rule, pred);
    const char* status = "MATCH";
    if (pred == expect) match++;
    else if (r.edge_class == 2 && expect == EDGE_MODEL_NORMAL) { known_fp++; status = "KNOWN-FP"; }
    else { other++; status = "MISMATCH"; }
    if (trig != SHOCK_TRIG_NONE) { if (r.shock_label) a_tp++; else a_fp++; } else if (r.shock_label) a_fn++;
    std::printf("[REPLAY] i=%d seq=%u class=%u shock=%u fault=%u pred=%d expect=%d %s rule=%d alarm=%s [M]\n",
         i, (unsigned)r.seq_id, (unsigned)r.edge_class, (unsigned)r.shock_label, (unsigned)r.fault_type, pred, expect,
         status, (int)rule, trig ? shock_trigger_name(trig) : "none");
  }
  std::printf("[REPLAY] end model match=%d known_fp=%d mismatch=%d n=%d | alarm rule OR model tp=%d fp=%d fn=%d [M]\n",
              match, known_fp, other, TEST_DATA_N, a_tp, a_fp, a_fn);
  return other == 0 ? 0 : 1;
}
