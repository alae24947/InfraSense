
#pragma once

#define EDGE_MODEL_VERSION    "edge-model-stub-0"   // real model: "edge-rf8d6-v2" (set by the export script)
#define EDGE_MODEL_IS_STUB    1                     // 0 in the generated file
#define EDGE_MODEL_N_FEATURES 4
#define EDGE_MODEL_NORMAL     0
#define EDGE_MODEL_SHOCK      1

#define EDGE_MODEL_STUB_SHOCK_G 0.05f               // same value as SHOCK_G_DEFAULT in config.h

static inline int edge_model_predict(const float x[EDGE_MODEL_N_FEATURES]) {
  // x[1] = peak_g
  return (x[1] >= EDGE_MODEL_STUB_SHOCK_G) ? EDGE_MODEL_SHOCK : EDGE_MODEL_NORMAL;
}