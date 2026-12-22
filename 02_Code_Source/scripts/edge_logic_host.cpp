// Host test of edge/edge_logic.h + edge/features_edge.h (the exact code the ESP32 runs, minus hardware).
// Prints PASS/FAIL lines, writes the generated MQTT messages as a `mosquitto_sub -v` log to argv[1]
// (checked afterwards by validate_contract.py --strict). Exit 1 on any FAIL.
#include <cstdio>
#include <cstring>
#include <cmath>
#include <initializer_list>
#include "config.h"
#include "features_edge.h"
#include "edge_logic.h"

static int fails = 0;
static void check(bool ok, const char* what, const char* detail = "") {
  std::printf("%s %s %s\n", ok ? "PASS" : "FAIL", what, detail);
  if (!ok) fails++;
}

static EdgeFeatures sim_window(SimVibration& s, float t_c, float d, float offset_g, float step_g = 0, int step_at = -1) {
  float x[FEAT_N];
  for (int i = 0; i < FEAT_N; i++) x[i] = offset_g + (i >= step_at && step_at >= 0 ? step_g : 0) + s.next(t_c, d);
  return compute_features(x);
}

static double mean_f(float t_c, float d, int nwin, uint32_t seed) {
  SimVibration s; s.init(SIM_F0_HZ, SIM_ALPHA_PCT_PER_C, SIM_T_REF_C, SIM_A_RMS_G, SIM_NOISE_RMS_G, FEAT_FS_HZ, seed);
  double acc = 0;
  for (int w = 0; w < nwin; w++) acc += sim_window(s, t_c, d, 0.0f).f_hz;
  return acc / nwin;
}

int main(int argc, char** argv) {
  char buf[MQTT_BUF], det[200];
  FILE* log = std::fopen(argc > 1 ? argv[1] : "edge_messages.log", "w");

  // 1. physics: f_hz follows f_sim (README Step 3 pass criteria)
  SimVibration s; s.init(SIM_F0_HZ, SIM_ALPHA_PCT_PER_C, SIM_T_REF_C, SIM_A_RMS_G, SIM_NOISE_RMS_G, FEAT_FS_HZ, 7);
  double f20 = mean_f(20, 0, 20, 1);
  std::snprintf(det, sizeof det, "(mean f_hz over 20 windows = %.4f, f_sim = %.4f)", f20, s.f_sim(20, 0));
  check(std::fabs(f20 - 6.84) < 0.05, "f_hz ~ 6.84 Hz at 20 degC, d = 0", det);
  double prev = 1e9; bool mono = true; char dl[160] = "";
  for (float d : {0.0f, 0.03f, 0.06f, 0.10f, 0.15f}) {
    double f = mean_f(20, d, 10, 3);
    std::snprintf(dl + std::strlen(dl), sizeof dl - std::strlen(dl), " d=%.2f:%.3f", d, f);
    if (f >= prev) mono = false;
    if (std::fabs(f - s.f_sim(20, d)) > 0.05) mono = false;
    prev = f;
  }
  check(mono, "f_hz falls with the damage pot and tracks f_sim within 0.05 Hz", dl);
  double f30 = mean_f(30, 0, 10, 5), f10 = mean_f(10, 0, 10, 5);
  std::snprintf(det, sizeof det, "(10 degC %.4f > 30 degC %.4f, alpha < 0)", f10, f30);
  check(f10 > f30, "temperature effect has the configured sign", det);

  // 2. shock rule: no false alarm on 500 nominal windows (~21 min); a 0.3 g step and a 0.1 g step are caught
  int fa = 0; float maxpk = 0;
  for (int w = 0; w < 500; w++) {
    EdgeFeatures f = sim_window(s, 20, 0, 0.0f);
    if (shock_rule(f.peak_g, SHOCK_G_DEFAULT)) fa++;
    if (f.peak_g > maxpk) maxpk = f.peak_g;
  }
  std::snprintf(det, sizeof det, "(%d false alarms, max nominal peak_g %.4f < %.2f)", fa, maxpk, SHOCK_G_DEFAULT);
  check(fa == 0, "no shock alarm on 500 nominal windows", det);
  EdgeFeatures fs = sim_window(s, 20, 0, 1.0f, 0.3f, 128);
  std::snprintf(det, sizeof det, "(peak_g %.4f)", fs.peak_g);
  check(shock_rule(fs.peak_g, SHOCK_G_DEFAULT), "accelX slider step 0.3 g mid-window -> shock", det);
  EdgeFeatures fs2 = sim_window(s, 20, 0, 0.0f, 0.1f, 200);
  check(shock_rule(fs2.peak_g, SHOCK_G_DEFAULT), "step 0.1 g near window end -> shock");
  {  // integer-domain shock_rule == plain float compare on every non-negative value (and no shock on NaN)
    int bad = 0; uint32_t r = 12345;
    const float edges[] = {0.0f, 1e-30f, 0.01f, 0.0107574f, 0.0499999f, 0.05f, 0.0500001f, 2.0f, INFINITY};
    for (float a : edges) for (float b : {0.01f, 0.05f, 0.0500001f, 2.0f}) if (shock_rule(a, b) != (a >= b)) bad++;
    for (int i = 0; i < 200000; i++) {
      r = r * 1664525u + 1013904223u; float a = (r >> 8) * (3.0f / 16777216.0f);
      r = r * 1664525u + 1013904223u; float b = 0.01f + (r >> 8) * (1.99f / 16777216.0f);
      if (shock_rule(a, b) != (a >= b)) bad++;
    }
    if (shock_rule(NAN, SHOCK_G_DEFAULT)) bad++;
    std::snprintf(det, sizeof det, "(%d differences on 200036 pairs)", bad);
    check(bad == 0, "integer shock_rule == float compare (peak >= shock_g), NaN -> no shock", det);
  }
  EdgeFeatures flat;
  { float x[FEAT_N]; for (int i = 0; i < FEAT_N; i++) x[i] = 1.0f; flat = compute_features(x); }
  check(flat.crest == 0 && flat.f_hz == 0 && !shock_rule(flat.peak_g, SHOCK_G_DEFAULT),
        "constant MPU value without injection -> degenerate window, no alarm");

  // 3. env flags and crack jump
  EnvReading e{21.5f, 54.0f, true, 400, adc_to_mm(400, CRACK_RANGE_MM), 0.0f};
  check(env_flags(e, CRACK_RAIL_ADC) == 0, "valid DHT22 + crack in range -> no env flag");
  EnvReading ebad = e; ebad.dht_ok = dht_valid(true, NAN, 50); ebad.crack_raw = 4095;
  check(env_flags(ebad, CRACK_RAIL_ADC) == (FLAG_DHT_ERR | FLAG_CRACK_ERR), "DHT NaN + crack at rail -> bits 1 and 2");
  check(!dht_valid(true, 120, 50) && !dht_valid(false, 20, 50) && dht_valid(true, 20, 50), "DHT range/status rules");
  float dd;
  check(crack_jump_rule(0.40f, true, 0.70f, true, CRACK_JUMP_MM_DEFAULT, &dd), "crack +0.30 mm in 2 s -> crack_jump");
  check(!crack_jump_rule(0.40f, true, 5.0f, false, CRACK_JUMP_MM_DEFAULT, &dd), "jump to the rail (sensor fault) -> no crack_jump");
  check(!crack_jump_rule(0.40f, true, 0.45f, true, CRACK_JUMP_MM_DEFAULT, &dd), "crack +0.05 mm -> no alert");

  // 4. messages -> log for IT-1
  const char* T = "m2i2a/equipe21/building1/";
  EdgeFeatures f = sim_window(s, 21.5f, 0, 0.0f);
  TelemetryIn m{NODE_ID, BLDG, FW_VERSION, 0, 1796457600000ULL, f.rms_g, f.peak_g, f.crest, f.f_hz, e,
                (uint8_t)(FLAG_SYNTHETIC | env_flags(e, CRACK_RAIL_ADC)), 4, 0, s.f_sim(21.5f, 0), SIM_A_RMS_G};
  int n = build_telemetry(buf, sizeof buf, m); std::fprintf(log, "%stelemetry %s\n", T, buf);
  std::printf("     telemetry %d B: %s\n", n, buf);
  check(n > 0 && n < 400, "telemetry fits the MQTT buffer");
  m.seq = 1; m.env = ebad; m.flags = FLAG_SYNTHETIC | env_flags(ebad, CRACK_RAIL_ADC) | FLAG_NO_CLOCK; m.ts_ms = 61234;
  m.env.crack_mm = adc_to_mm(4095, CRACK_RANGE_MM);
  check(build_telemetry(buf, sizeof buf, m) > 0, "telemetry with DHT error (nulls) + crack rail + no clock");
  std::fprintf(log, "%stelemetry %s\n", T, buf);
  m.seq = 2; m.env = e; m.rms_g = flat.rms_g; m.peak_g = flat.peak_g; m.crest = 0; m.f_hz = 0; m.flags = FLAG_SYNTHETIC;
  build_telemetry(buf, sizeof buf, m); std::fprintf(log, "%stelemetry %s\n", T, buf);
  m.seq = 3; m.rms_g = fs.rms_g; m.peak_g = fs.peak_g; m.crest = fs.crest; m.f_hz = fs.f_hz; m.flags = (uint8_t)(FLAG_SYNTHETIC | FLAG_SHOCK | FLAG_OVERFLOW | fs.flags); m.overflow = 2;
  build_telemetry(buf, sizeof buf, m); std::fprintf(log, "%stelemetry %s\n", T, buf);
  m.seq = 4; m.flags = 0; m.rms_g = f.rms_g; m.peak_g = f.peak_g; m.crest = f.crest; m.f_hz = f.f_hz;   // real sensor, no sim block
  build_telemetry(buf, sizeof buf, m); std::fprintf(log, "%stelemetry %s\n", T, buf);
  build_alert(buf, sizeof buf, NODE_ID, BLDG, 0, 1796457612340ULL, "shock", fs.peak_g, SHOCK_G_DEFAULT, 912, FLAG_SYNTHETIC | FLAG_SHOCK);
  std::fprintf(log, "%salert %s\n", T, buf);
  build_alert(buf, sizeof buf, NODE_ID, BLDG, 1, 1796457614000ULL, "crack_jump", 0.30f, CRACK_JUMP_MM_DEFAULT, 0, FLAG_SYNTHETIC);
  std::fprintf(log, "%salert %s\n", T, buf);
  build_alert(buf, sizeof buf, NODE_ID, BLDG, 2, 1796457615000ULL, "test", 0, 0, 0, FLAG_SYNTHETIC);
  std::fprintf(log, "%salert %s\n", T, buf);
  check(std::strstr(buf, "trigger") == nullptr, "alert built without trigger has no trigger field (crack_jump, test, older shock)");
  // option B alerts: rule+model above the threshold, model only below it (both must pass IT-1 --strict)
  n = build_alert(buf, sizeof buf, NODE_ID, BLDG, 3, 1796457616000ULL, "shock", fs.peak_g, SHOCK_G_DEFAULT, 905,
                  FLAG_SYNTHETIC | FLAG_SHOCK, shock_trigger_name(SHOCK_TRIG_BOTH));
  std::fprintf(log, "%salert %s\n", T, buf);
  check(n > 0 && std::strstr(buf, ",\"trigger\":\"both\"}") != nullptr, "shock alert carries trigger \"both\"", buf);
  n = build_alert(buf, sizeof buf, NODE_ID, BLDG, 4, 1796457617000ULL, "shock", 0.0436302f, SHOCK_G_DEFAULT, 870,
                  FLAG_SYNTHETIC | FLAG_SHOCK, shock_trigger_name(SHOCK_TRIG_MODEL));
  std::fprintf(log, "%salert %s\n", T, buf);
  check(n > 0 && std::strstr(buf, ",\"trigger\":\"model\"}") != nullptr, "model-only shock alert below the rule threshold", buf);
  check(build_alert(buf, 60, NODE_ID, BLDG, 5, 1796457613500ULL, "shock", 0.1f, 0.05f, 1, 0, "model") == -1,
        "too-small buffer for an alert with trigger is detected");
  build_status(buf, sizeof buf, NODE_ID, true, FW_VERSION, FW_VERSION, 1796457600000ULL); std::fprintf(log, "%sstatus %s\n", T, buf);
  build_status(buf, sizeof buf, NODE_ID, false, "", "", 0); std::fprintf(log, "%sstatus %s\n", T, buf);
  check(build_telemetry(buf, 40, m) == -1, "too-small buffer is detected (no truncated JSON sent)");

  // 4b. option B alarm decision (edge_logic.h shock_decision): rule OR model, nothing on an invalid window
  {
    int bad = 0;
    for (int ok = 0; ok < 2; ok++) for (int r = 0; r < 2; r++) for (int mp = 0; mp < 2; mp++) {
      const uint8_t t = shock_decision(ok, r, mp);
      const uint8_t want = !ok ? SHOCK_TRIG_NONE : (uint8_t)((r ? SHOCK_TRIG_RULE : 0) | (mp ? SHOCK_TRIG_MODEL : 0));
      if (t != want) bad++;
    }
    check(bad == 0, "shock_decision truth table: alarm = rule OR model on a valid window, none on an invalid one");
    check(shock_decision(true, false, 1) == SHOCK_TRIG_MODEL && shock_decision(true, true, 0) == SHOCK_TRIG_RULE &&
          shock_decision(true, false, 0) == SHOCK_TRIG_NONE && shock_decision(false, true, 1) == SHOCK_TRIG_NONE,
          "model alone raises the alarm; rule alone raises it; MPU error blocks both");
    check(shock_decision(true, false, -1) == SHOCK_TRIG_NONE && shock_decision(true, false, 2) == SHOCK_TRIG_NONE,
          "only model output 1 counts as a shock (no other value)");
    check(!std::strcmp(shock_trigger_name(SHOCK_TRIG_RULE), "rule") && !std::strcmp(shock_trigger_name(SHOCK_TRIG_MODEL), "model") &&
          !std::strcmp(shock_trigger_name(SHOCK_TRIG_BOTH), "both") && shock_trigger_name(SHOCK_TRIG_NONE) == nullptr,
          "trigger names match alert.schema.json");
    const float good[4] = {0.01f, 0.05f, 5.0f, 6.84f}, nanx[4] = {0.01f, NAN, 5.0f, 6.84f}, infx[4] = {0.01f, 0.05f, INFINITY, 6.84f};
    check(features_finite(good) && !features_finite(nanx) && !features_finite(infx), "non-finite feature -> invalid window");
  }

  // 5. cmd/model parser
  ModelParams cur{SHOCK_G_DEFAULT, CRACK_JUMP_MM_DEFAULT, TELEMETRY_EVERY_N_WINDOWS}, out = cur;
  char ver[24]; const char* why;
  struct { const char* json; bool ok; const char* name; } cases[] = {
    {"{\"schema\":1,\"version\":\"edge-0.2.1\",\"params\":{}}", true, "README Step 1a downlink"},
    {"{\"schema\":1,\"version\":\"edge-0.3.0\",\"params\":{\"shock_g\":0.08,\"telemetry_every_n_windows\":2}}", true, "params applied"},
    {" { \"params\" : { \"crack_jump_mm\" : 0.5 } , \"version\" : \"edge-1.0.0\" , \"schema\" : 1 } ", true, "any key order + spaces"},
    {"{\"schema\":1,\"version\":\"edge-0.2.0\",\"params\":{}}", false, "same version"},
    {"{\"schema\":1,\"version\":\"edge-0.1.9\",\"params\":{}}", false, "older version"},
    {"{\"schema\":2,\"version\":\"edge-0.2.1\",\"params\":{}}", false, "schema 2"},
    {"{\"schema\":1,\"version\":\"edge-0.2.1\",\"params\":{\"wifi_pass\":1}}", false, "unknown param"},
    {"{\"schema\":1,\"version\":\"edge-0.2.1\",\"params\":{\"shock_g\":0}}", false, "shock_g out of range"},
    {"{\"schema\":1,\"version\":\"edge-0.2.1\",\"params\":{\"telemetry_every_n_windows\":2.5}}", false, "non-integer N"},
    {"{\"schema\":1,\"version\":\"edge-0.2.1\",\"params\":{},\"cmd\":\"reboot\"}", false, "unknown key"},
    {"{\"schema\":1,\"version\":\"edge-0.2.1\"}", false, "missing params"},
    {"{\"schema\":1,\"version\":\"1.0\",\"params\":{}}", false, "bad version format"},
    {"{\"schema\":1,\"version\":\"edge-0.2.1\",\"params\":{}} x", false, "trailing data"},
    {"hack", false, "not JSON"},
    {"", false, "empty (retained clear)"},
  };
  for (auto& c : cases) {
    bool ok = parse_cmd_model(c.json, FW_VERSION, cur, &out, ver, sizeof ver, &why);
    std::snprintf(det, sizeof det, "(%s)", why);
    char name[120]; std::snprintf(name, sizeof name, "cmd/model %s: %s", c.ok ? "accept" : "reject", c.name);
    check(ok == c.ok, name, det);
  }
  parse_cmd_model(cases[1].json, FW_VERSION, cur, &out, ver, sizeof ver, &why);
  check(out.shock_g == 0.08f && out.telemetry_every_n_windows == 2 && out.crack_jump_mm == cur.crack_jump_mm &&
        !std::strcmp(ver, "edge-0.3.0"), "accepted params update only the given keys");

  std::fclose(log);
  std::printf("\nEDGE LOGIC: %s (%d FAIL)\n", fails ? "FAIL" : "all PASS", fails);
  return fails ? 1 : 0;
}
