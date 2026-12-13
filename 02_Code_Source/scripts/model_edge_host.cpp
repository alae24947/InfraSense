// Host test of edge/model_edge.h (task B2): the interface the firmware relies on.
// Built and run by scripts/run_model_edge_host.sh. Exit 0 = all PASS.
// Checks: the macros exist with the right values, edge_model_predict() accepts a const float[4]
// and returns only 0 or 1 on typical, degenerate and extreme inputs, and (stub only) follows the 0.05 g rule.
#include <cstdio>
#include "model_edge.h"

static int n_pass = 0, n_fail = 0;

static void check(const char *name, bool ok) {
  std::printf("%s %s\n", ok ? "PASS" : "FAIL", name);
  if (ok) n_pass++; else n_fail++;
}

int main() {
  std::printf("model_edge.h version=%s stub=%d\n", EDGE_MODEL_VERSION, EDGE_MODEL_IS_STUB);
  check("EDGE_MODEL_N_FEATURES == 4", EDGE_MODEL_N_FEATURES == 4);
  check("EDGE_MODEL_NORMAL == 0 and EDGE_MODEL_SHOCK == 1", EDGE_MODEL_NORMAL == 0 && EDGE_MODEL_SHOCK == 1);

  // { rms_g, peak_g, crest, f_hz }
  const float inputs[][EDGE_MODEL_N_FEATURES] = {
    {0.0049f, 0.0116f, 2.35f, 6.84f},     // ambient window (dataset-like values)
    {0.1300f, 1.7100f, 13.2f, 7.71f},     // strong shock
    {0.0f, 0.0f, 0.0f, 0.0f},             // degenerate window (stuck/dropout: crest = f_hz = 0)
    {3.0f, 16.0f, 16.0f, 20.0f},          // extreme values
  };
  const int n = sizeof(inputs) / sizeof(inputs[0]);
  bool only01 = true;
  for (int i = 0; i < n; i++) {
    int y = edge_model_predict(inputs[i]);
    only01 = only01 && (y == EDGE_MODEL_NORMAL || y == EDGE_MODEL_SHOCK);
  }
  check("edge_model_predict returns only 0 or 1", only01);

#if EDGE_MODEL_IS_STUB
  check("stub: ambient window -> normal", edge_model_predict(inputs[0]) == EDGE_MODEL_NORMAL);
  check("stub: strong shock -> shock", edge_model_predict(inputs[1]) == EDGE_MODEL_SHOCK);
  const float at_threshold[EDGE_MODEL_N_FEATURES] = {0.01f, 0.05f, 5.0f, 6.84f};
  check("stub: peak_g = 0.05 g -> shock (>=, same as the firmware rule)",
        edge_model_predict(at_threshold) == EDGE_MODEL_SHOCK);
#endif

  std::printf("MODEL_EDGE HOST: %d PASS, %d FAIL\n", n_pass, n_fail);
  return n_fail == 0 ? 0 : 1;
}