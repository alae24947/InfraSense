// edge_logic.h - hardware-free Edge logic, shared by firmware.ino and the host test (scripts/edge_logic_host.cpp).
// Vibration injection (P13), sensor-error flags, local alarm rules, JSON message builders, cmd/model parser.
// Message format = 02_Code_Source/contract/schemas (schema 1). No Arduino, no heap.
#pragma once
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// ---------------------------------------------------------------- flags (contract common.schema.json)
enum : uint8_t {
  FLAG_MPU_ERR = 1 << 0,
  FLAG_DHT_ERR = 1 << 1,
  FLAG_CRACK_ERR = 1 << 2,
  FLAG_OVERFLOW = 1 << 3,
  FLAG_SHOCK = 1 << 4,
  FLAG_SYNTHETIC = 1 << 5,
  FLAG_NO_CLOCK = 1 << 6,
  FLAG_PEAK_OOR = 1 << 7,   // [A] dominant peak outside [1,20] Hz: f_hz = 0 (B3/P6)
};

// ---------------------------------------------------------------- vibration injection (README P13)
struct SimVibration {
  float f0_hz, alpha_pct, t_ref_c, a_rms_g, noise_rms_g, fs_hz;
  double phase;
  uint32_t rng;
  bool have_spare;
  float spare;

  void init(float f0, float alpha, float tref, float a_rms, float noise_rms, float fs, uint32_t seed) {
    f0_hz = f0; alpha_pct = alpha; t_ref_c = tref; a_rms_g = a_rms; noise_rms_g = noise_rms; fs_hz = fs;
    phase = 0; rng = seed ? seed : 2027u; have_spare = false; spare = 0;
  }
  // f_sim = f0 * (1 + alpha/100 * (T - Tref)) * (1 - d)   (same model as gen_config.py f_healthy and d)
  float f_sim(float t_c, float d) const {
    return f0_hz * (1.0f + alpha_pct / 100.0f * (t_c - t_ref_c)) * (1.0f - d);
  }
  float uniform() {                      // xorshift32 -> (0, 1)
    rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
    return ((rng >> 8) + 0.5f) / 16777216.0f;
  }
  float gauss() {                        // Box-Muller, unit variance
    if (have_spare) { have_spare = false; return spare; }
    float u1 = uniform(), u2 = uniform();
    float r = sqrtf(-2.0f * logf(u1));
    spare = r * sinf(6.2831853f * u2); have_spare = true;
    return r * cosf(6.2831853f * u2);
  }
  // One sample in g; phase accumulates, so f can change smoothly while running.
  float next(float t_c, float d) {
    float s = a_rms_g * 1.41421356f * (float)sin(phase) + noise_rms_g * gauss();
    phase += 2.0 * M_PI * f_sim(t_c, d) / fs_hz;
    if (phase > 2.0 * M_PI) phase -= 2.0 * M_PI;
    return s;
  }
};

// ---------------------------------------------------------------- environment readings and their error flags
struct EnvReading {
  float t_c, rh;        // DHT22
  bool dht_ok;
  int crack_raw;        // ADC 0..4095
  float crack_mm;
  float d;              // damage pot -> d (simulation control)
};

inline bool dht_valid(bool status_ok, float t, float h) {
  return status_ok && !isnan(t) && !isnan(h) && t >= -40 && t <= 80 && h >= 0 && h <= 100;
}
inline float adc_to_mm(int raw, float range_mm) { return range_mm * (float)raw / 4095.0f; }
inline bool crack_out_of_range(int raw, int rail) { return raw <= rail || raw >= 4095 - rail; }

inline uint8_t env_flags(const EnvReading& e, int rail) {
  uint8_t f = 0;
  if (!e.dht_ok) f |= FLAG_DHT_ERR;
  if (crack_out_of_range(e.crack_raw, rail)) f |= FLAG_CRACK_ERR;
  return f;
}

// ---------------------------------------------------------------- local alarm rules [A]
// shock_rule = (peak_g >= shock_g), decided on the IEEE-754 bit patterns as integers: for finite or infinite
// non-negative floats the integer order is the float order, so the result does not depend on FPU registers.
// Why: 14 Dec 2026, Wokwi, edge-0.2.0, nothing touched: one alert with peak_g = 0.01076 < 0.05 (same value in
// the [SHOCK] line and the alert), i.e. only the float comparison was wrong (decisions.md). NaN or negative -> no shock.
inline uint32_t float_bits(float v) { uint32_t u; memcpy(&u, &v, sizeof u); return u; }
inline bool shock_rule(float peak_g, float shock_g) {
  const uint32_t p = float_bits(peak_g), s = float_bits(shock_g);
  if ((p | s) & 0x80000000u) return false;                  // negative (shock_g is validated in [0.01, 2])
  if (p > 0x7f800000u || s > 0x7f800000u) return false;     // NaN
  return p >= s;
}

// Shock alarm of one window, Jalon 3 option B: rule OR compressed forest (edge_model_predict() == 1).
// Chosen on validation (ia/training/results_edge_decision_v2.md): highest recall (0.992 vs 0.734 for the rule alone);
// AND would lose every shock the rule misses. The rule stays because cmd/model tunes it (shock_g) and it does not
// depend on what the forest learned from synthetic data. Cost: OR keeps the rule's false alarms (sensor-fault windows).
// No decision on an invalid window (MPU6050 I2C error, or a non-finite feature): both detectors are skipped.
constexpr uint8_t SHOCK_TRIG_NONE = 0, SHOCK_TRIG_RULE = 1, SHOCK_TRIG_MODEL = 2, SHOCK_TRIG_BOTH = 3;
inline bool features_finite(const float x[4]) {
  for (int i = 0; i < 4; i++) if (!isfinite(x[i])) return false;
  return true;
}
inline uint8_t shock_decision(bool window_ok, bool rule_fired, int model_pred) {
  if (!window_ok) return SHOCK_TRIG_NONE;
  return (uint8_t)((rule_fired ? SHOCK_TRIG_RULE : 0) | (model_pred == 1 ? SHOCK_TRIG_MODEL : 0));
}
inline const char* shock_trigger_name(uint8_t t) {   // alert field "trigger" (contract alert.schema.json)
  return t == SHOCK_TRIG_BOTH ? "both" : t == SHOCK_TRIG_MODEL ? "model" : t == SHOCK_TRIG_RULE ? "rule" : nullptr;
}

// Crack jump between two consecutive VALID readings (a reading at the rails is a sensor fault, not a crack).
inline bool crack_jump_rule(float prev_mm, bool prev_ok, float now_mm, bool now_ok, float jump_mm, float* delta) {
  *delta = now_mm - prev_mm;
  return prev_ok && now_ok && fabsf(*delta) >= jump_mm;
}

// ---------------------------------------------------------------- JSON builders (contract schema 1)
// Numbers use %.7g (7 significant digits): crest = peak/rms stays consistent on the wire even for tiny rms.
struct TelemetryIn {
  const char *node, *bldg, *fw;
  uint32_t seq;
  uint64_t ts_ms;
  float rms_g, peak_g, crest, f_hz;
  EnvReading env;
  uint8_t flags;
  uint16_t n_win;
  uint32_t overflow;
  float f_sim_hz, a_rms_g;   // used only if flags has FLAG_SYNTHETIC
};

inline int fmt_num_or_null(char* b, size_t n, float v, bool ok, const char* fmt) {
  return ok ? snprintf(b, n, fmt, (double)v) : snprintf(b, n, "null");
}

inline int build_telemetry(char* out, size_t n, const TelemetryIn& m) {
  char t[24], h[24];
  const bool dht = !(m.flags & FLAG_DHT_ERR);
  fmt_num_or_null(t, sizeof t, m.env.t_c, dht, "%.2f");
  fmt_num_or_null(h, sizeof h, m.env.rh, dht, "%.1f");
  int k = snprintf(out, n,
      "{\"schema\":1,\"node\":\"%s\",\"bldg\":\"%s\",\"seq\":%lu,\"ts_ms\":%llu,\"fw\":\"%s\","
      "\"rms_g\":%.7g,\"peak_g\":%.7g,\"crest\":%.7g,\"f_hz\":%.4f,\"t_c\":%s,\"rh\":%s,\"crack_mm\":%.3f,"
      "\"flags\":%u,\"n_win\":%u,\"overflow\":%lu",
      m.node, m.bldg, (unsigned long)m.seq, (unsigned long long)m.ts_ms, m.fw,
      (double)m.rms_g, (double)m.peak_g, (double)m.crest, (double)m.f_hz, t, h, (double)m.env.crack_mm,
      (unsigned)m.flags, (unsigned)m.n_win, (unsigned long)m.overflow);
  if (k < 0 || (size_t)k >= n) return -1;
  int k2 = (m.flags & FLAG_SYNTHETIC)
      ? snprintf(out + k, n - k, ",\"sim\":{\"f_sim_hz\":%.4f,\"d\":%.4f,\"a_rms_g\":%.4f}}",
                 (double)m.f_sim_hz, (double)m.env.d, (double)m.a_rms_g)
      : snprintf(out + k, n - k, "}");
  return (k2 < 0 || (size_t)(k + k2) >= n) ? -1 : k + k2;
}

// trigger: "rule" | "model" | "both" for a shock alert (which detector fired), nullptr = field omitted (other types).
inline int build_alert(char* out, size_t n, const char* node, const char* bldg, uint32_t seq, uint64_t ts_ms,
                       const char* type, float value, float threshold, uint32_t latency_us, uint8_t flags,
                       const char* trigger = nullptr) {
  int k = snprintf(out, n,
      "{\"schema\":1,\"node\":\"%s\",\"bldg\":\"%s\",\"seq\":%lu,\"ts_ms\":%llu,\"type\":\"%s\","
      "\"value\":%.7g,\"threshold\":%.7g,\"latency_us\":%lu,\"flags\":%u%s%s%s}",
      node, bldg, (unsigned long)seq, (unsigned long long)ts_ms, type, (double)value, (double)threshold,
      (unsigned long)latency_us, (unsigned)flags,
      trigger ? ",\"trigger\":\"" : "", trigger ? trigger : "", trigger ? "\"" : "");
  return (k < 0 || (size_t)k >= n) ? -1 : k;
}

inline int build_status(char* out, size_t n, const char* node, bool online, const char* fw, const char* model,
                        uint64_t ts_ms) {
  int k = online
      ? snprintf(out, n, "{\"schema\":1,\"node\":\"%s\",\"state\":\"online\",\"fw\":\"%s\",\"model\":\"%s\",\"ts_ms\":%llu}",
                 node, fw, model, (unsigned long long)ts_ms)
      : snprintf(out, n, "{\"schema\":1,\"node\":\"%s\",\"state\":\"offline\"}", node);
  return (k < 0 || (size_t)k >= n) ? -1 : k;
}

// ---------------------------------------------------------------- cmd/model downlink (README P20)
// Accepts ONLY {"schema":1,"version":"edge-X.Y.Z","params":{<known numeric keys in range>}}; any other key,
// type or range -> rejected with a reason. Applied only if version > running version.
struct ModelParams {
  float shock_g;
  float crack_jump_mm;
  int telemetry_every_n_windows;
};

struct JsonCursor {
  const char* p;
  void ws() { while (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r') p++; }
  bool ch(char c) { ws(); if (*p != c) return false; p++; return true; }
  bool str(char* out, size_t n) {          // simple strings only (no escapes needed by the contract)
    ws(); if (*p != '"') return false; p++;
    size_t i = 0;
    while (*p && *p != '"') { if (*p == '\\' || i + 1 >= n) return false; out[i++] = *p++; }
    if (*p != '"') return false;
    p++; out[i] = 0; return true;
  }
  bool num(double* v) {
    ws(); char* e; *v = strtod(p, &e);
    if (e == p) return false;
    p = e; return true;
  }
};

inline bool parse_version(const char* s, int v[3]) {
  int n = 0;
  if (sscanf(s, "edge-%d.%d.%d%n", &v[0], &v[1], &v[2], &n) != 3 || s[n] != 0) return false;
  return v[0] >= 0 && v[1] >= 0 && v[2] >= 0;
}
inline int compare_version(const int a[3], const int b[3]) {
  for (int i = 0; i < 3; i++) if (a[i] != b[i]) return a[i] < b[i] ? -1 : 1;
  return 0;
}

// Returns true and fills *out (starting from *cur) if the command is valid AND newer than running_version.
inline bool parse_cmd_model(const char* json, const char* running_version, const ModelParams& cur, ModelParams* out,
                            char* new_version, size_t nv, const char** reason) {
  JsonCursor c{json};
  ModelParams m = cur;
  bool have_schema = false, have_version = false, have_params = false;
  char key[32], ver[24] = {0};
  *reason = "malformed JSON";
  if (!c.ch('{')) return false;
  if (!c.ch('}')) {
    do {
      if (!c.str(key, sizeof key) || !c.ch(':')) return false;
      if (!strcmp(key, "schema")) {
        double v; if (!c.num(&v) || v != 1) { *reason = "schema != 1"; return false; }
        have_schema = true;
      } else if (!strcmp(key, "version")) {
        if (!c.str(ver, sizeof ver)) { *reason = "bad version"; return false; }
        have_version = true;
      } else if (!strcmp(key, "params")) {
        if (!c.ch('{')) { *reason = "params not an object"; return false; }
        if (!c.ch('}')) {
          do {
            double v;
            if (!c.str(key, sizeof key) || !c.ch(':')) return false;
            if (!c.num(&v)) { *reason = "param not a number"; return false; }
            if (!strcmp(key, "shock_g")) {
              if (v < 0.01 || v > 2.0) { *reason = "shock_g out of [0.01, 2]"; return false; }
              m.shock_g = (float)v;
            } else if (!strcmp(key, "crack_jump_mm")) {
              if (v < 0.05 || v > 5.0) { *reason = "crack_jump_mm out of [0.05, 5]"; return false; }
              m.crack_jump_mm = (float)v;
            } else if (!strcmp(key, "telemetry_every_n_windows")) {
              if (v != floor(v) || v < 1 || v > 64) { *reason = "telemetry_every_n_windows out of 1..64"; return false; }
              m.telemetry_every_n_windows = (int)v;
            } else { *reason = "unknown param"; return false; }
          } while (c.ch(','));
          if (!c.ch('}')) return false;
        }
        have_params = true;
      } else { *reason = "unknown key"; return false; }
    } while (c.ch(','));
    if (!c.ch('}')) return false;
  }
  c.ws();
  if (*c.p) { *reason = "trailing data"; return false; }
  if (!have_schema || !have_version || !have_params) { *reason = "missing schema/version/params"; return false; }
  int vn[3], vr[3];
  if (!parse_version(ver, vn)) { *reason = "bad version"; return false; }
  if (!parse_version(running_version, vr) || compare_version(vn, vr) <= 0) { *reason = "version not newer"; return false; }
  *out = m;
  snprintf(new_version, nv, "%s", ver);
  *reason = "ok";
  return true;
}
