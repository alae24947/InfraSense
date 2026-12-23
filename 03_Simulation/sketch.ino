// InfraSense Team 21 - Edge node firmware (ESP32, Arduino core 2.x or 3.x, FreeRTOS). Jalon 2 prototype.
// Sensors: MPU6050 (X axis, 100 Hz, I2C), DHT22 (temperature/humidity), crack-gauge potentiometer.
// Simulation control: damage potentiometer (README P13, vibration injection, flag bit 5).
// Actuators: buzzer + LED (local alarm, works without network = IT-7).
//
// Tasks (README Step 3):                         core  prio  trigger
//   timer ISR   100 Hz hw timer -> notify acq     1     -     hardware timer
//   acq         MPU6050 + s_sim -> 256 window    1     4     task notification from ISR
//   proc        features, flags, alarm, msgs     1     3     qWin (queue)
//   comm        the ONLY Wi-Fi/MQTT user         0     2     qMsg (queue) + MQTT loop
//   env         DHT22 + pots every 2 s           0     1     vTaskDelayUntil; envMutex protects gEnv
// The DHT22 read blocks with interrupts off for ~5 ms: env runs on core 0, the timer ISR on core 1 (P15).
//
// Serial commands (Wokwi serial monitor): t = send a test alert (QoS 1)   s = stats (jitter, stacks, queues)
//                                         c = capture a 2 s chronogram trace and dump it ([TR] lines)
#include <Arduino.h>
#include <WiFi.h>
#include <Wire.h>
#include <MQTT.h>          // library "MQTT" by Joel Gaehwiler (256dpi/arduino-mqtt): QoS 1 publish (P16)
#include <DHTesp.h>        // library "DHT sensor library for ESPx"
#include <time.h>
#include <sys/time.h>
#include "config.h"
#include "features_edge.h"
#include "edge_logic.h"
#include "model_edge.h"
#ifdef IT8_REPLAY
#include "it8_vectors.h"   // pio run -e it8: on-device IT-8 (scripts/make_it8_vectors_h.py)
#endif

#ifndef REPLAY_MODE
#define REPLAY_MODE 0
#endif
#if REPLAY_MODE
#include "test_data.h"
#endif

// ---------------------------------------------------------------- shared objects
struct WindowMsg {
  float x[FEAT_N];
  uint32_t index;          // window counter
  uint8_t flags;           // MPU error / overflow seen while filling
  uint32_t t_ready_us;     // micros() when the last sample was stored
  float t_c, d;            // simulation inputs used for this window
};
enum MsgKind : uint8_t { MSG_TELEMETRY, MSG_ALERT };
struct OutMsg {
  MsgKind kind;
  uint32_t seq;
  uint8_t attempts;   // alert publish attempts (P29)
  char payload[MQTT_BUF - 64];
};

static QueueHandle_t qWin, qMsg;
static SemaphoreHandle_t envMutex, logMutex;
static TaskHandle_t hAcq, hProc, hComm, hEnv;
static hw_timer_t* timer;
static TimerHandle_t alarmOffTimer;      // FreeRTOS software timer: buzzer/LED off after ALARM_HOLD_MS

static EnvReading gEnv = {SIM_T_REF_C, 50.0f, false, 0, 0.0f, 0.0f};   // protected by envMutex
static ModelParams gParams = {SHOCK_G_DEFAULT, CRACK_JUMP_MM_DEFAULT, TELEMETRY_EVERY_N_WINDOWS};
static char gModelVersion[24] = FW_VERSION;
static portMUX_TYPE paramsMux = portMUX_INITIALIZER_UNLOCKED;

static volatile uint32_t gOverflow = 0, gMsgDropped = 0, gMissedTicks = 0;
static volatile uint32_t gJitN = 0, gJitMin = UINT32_MAX, gJitMax = 0;
static volatile uint64_t gJitSum = 0;
static volatile uint32_t gInferUs = 0, gInferMaxUs = 0, gLastAlarmLatencyUs = 0;
static volatile bool gMqttUp = false;
static volatile bool gStatusDirty = false;   // D9: re-publish status (new model version) from the comm loop

// ---------------------------------------------------------------- logging + chronogram trace
static void slog(const char* fmt, ...) {
  char b[MQTT_BUF + 96];
  va_list ap; va_start(ap, fmt); vsnprintf(b, sizeof b, fmt, ap); va_end(ap);
  xSemaphoreTake(logMutex, portMAX_DELAY);
  Serial.println(b);
  xSemaphoreGive(logMutex);
}

enum : uint8_t { TR_ACQ, TR_PROC, TR_COMM, TR_ENV };
struct TraceEv { uint32_t us; uint8_t task, start; };
static TraceEv gTrace[600];
static volatile int gTraceN = -1;        // -1 = off; >= 0 = recording
static portMUX_TYPE traceMux = portMUX_INITIALIZER_UNLOCKED;
static inline void trace(uint8_t task, uint8_t start) {
  if (gTraceN < 0) return;
  portENTER_CRITICAL(&traceMux);
  if (gTraceN >= 0 && gTraceN < (int)(sizeof gTrace / sizeof gTrace[0])) gTrace[gTraceN++] = {micros(), task, start};
  portEXIT_CRITICAL(&traceMux);
}

// ---------------------------------------------------------------- time
static bool clockSynced() { return time(nullptr) > 1700000000; }
static uint64_t nowMs() {
  if (!clockSynced()) return millis();
  struct timeval tv; gettimeofday(&tv, nullptr);
  return (uint64_t)tv.tv_sec * 1000ULL + tv.tv_usec / 1000;
}

// ---------------------------------------------------------------- alarm (buzzer + LED)
static void alarmOff(TimerHandle_t) { noTone(PIN_BUZZER); digitalWrite(PIN_LED, LOW); }
static void alarmOn() {
  digitalWrite(PIN_LED, HIGH);
  tone(PIN_BUZZER, 2000);
  xTimerReset(alarmOffTimer, 0);
}

static void queueMsg(MsgKind kind, uint32_t seq, const char* payload) {
  OutMsg m; m.kind = kind; m.seq = seq; m.attempts = 0;
  snprintf(m.payload, sizeof m.payload, "%s", payload);
  if (xQueueSend(qMsg, &m, 0) != pdTRUE) gMsgDropped++;   // never block the real-time path
}

static uint32_t gAlertSeq = 0;           // used by proc and env: protected by paramsMux
static uint32_t nextAlertSeq() { portENTER_CRITICAL(&paramsMux); uint32_t s = gAlertSeq++; portEXIT_CRITICAL(&paramsMux); return s; }

static void raiseAlert(const char* type, float value, float threshold, uint32_t latency_us, uint8_t flags,
                       const char* trigger = nullptr) {
  char b[MQTT_BUF - 64];
  uint32_t seq = nextAlertSeq();
  build_alert(b, sizeof b, NODE_ID, BLDG, seq, nowMs(), type, value, threshold, latency_us, flags, trigger);
  queueMsg(MSG_ALERT, seq, b);
}

// ---------------------------------------------------------------- MPU6050 (raw I2C, +-2 g, 16384 LSB/g)
static bool mpuWrite(uint8_t reg, uint8_t v) {
  Wire.beginTransmission(MPU_ADDR); Wire.write(reg); Wire.write(v);
  return Wire.endTransmission() == 0;
}
static bool mpuInit() {
  Wire.beginTransmission(MPU_ADDR); Wire.write(0x75);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom((uint8_t)MPU_ADDR, (uint8_t)1) != 1) return false;
  uint8_t who = Wire.read();
  return (who == 0x68 || who == 0x98 || who == 0x70) && mpuWrite(0x6B, 0x00) && mpuWrite(0x1C, 0x00) && mpuWrite(0x1A, 0x03);
}
static bool mpuReadX(float* g) {
  Wire.beginTransmission(MPU_ADDR); Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom((uint8_t)MPU_ADDR, (uint8_t)2) != 2) return false;
  int16_t raw = (int16_t)((Wire.read() << 8) | Wire.read());
  *g = raw / 16384.0f;
  return true;
}

// ---------------------------------------------------------------- timer ISR: only wakes acq
static void IRAM_ATTR onTimer() {
  BaseType_t woken = pdFALSE;
  vTaskNotifyGiveFromISR(hAcq, &woken);
  if (woken) portYIELD_FROM_ISR();
}

// ---------------------------------------------------------------- acq task (prio 4, core 1)
static void taskAcq(void*) {
  static WindowMsg w;                  // static: 1 KB not on the task stack
  SimVibration sim;
  sim.init(SIM_F0_HZ, SIM_ALPHA_PCT_PER_C, SIM_T_REF_C, SIM_A_RMS_G, SIM_NOISE_RMS_G, FEAT_FS_HZ, (uint32_t)esp_random());
  int i = 0; uint32_t idx = 0, last = 0; float lastG = 0;
  w.flags = 0;
  for (;;) {
    uint32_t n = ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
    trace(TR_ACQ, 1);
    uint32_t now = micros();
    if (n > 1) { gMissedTicks += n - 1; w.flags |= FLAG_OVERFLOW; }
    if (last) {
      uint32_t p = now - last;
      gJitN++; gJitSum += p; if (p < gJitMin) gJitMin = p; if (p > gJitMax) gJitMax = p;
    }
    last = now;
    if (i == 0) {                      // simulation inputs fixed for the whole window
      xSemaphoreTake(envMutex, portMAX_DELAY);
      w.t_c = gEnv.dht_ok ? gEnv.t_c : SIM_T_REF_C; w.d = gEnv.d;
      xSemaphoreGive(envMutex);
    }
    float g;
    if (mpuReadX(&g)) lastG = g; else { g = lastG; w.flags |= FLAG_MPU_ERR; }
#if SIM_ENABLED && !REPLAY_MODE
    g += sim.next(w.t_c, w.d);
#endif
    w.x[i++] = g;
    if (i == FEAT_N) {
      w.index = idx++; w.t_ready_us = micros();
      if (xQueueSend(qWin, &w, 0) != pdTRUE) {          // full: drop the OLDEST window, keep the newest
        static WindowMsg old; xQueueReceive(qWin, &old, 0);
        gOverflow++; w.flags |= FLAG_OVERFLOW;
        xQueueSend(qWin, &w, 0);
      }
      i = 0; w.flags = 0;
    }
    trace(TR_ACQ, 0);
  }
}

// ---------------------------------------------------------------- proc task (prio 3, core 1)
static void taskProc(void*) {
#if REPLAY_MODE
  // D2: replay labelled rows from test_data.h (no sensors). Compares edge model vs shock_label, and shows the option B
  // alarm (rule OR model). Same code and output format as scripts/replay_edge_host.cpp (PC), compared line by line by
  // scripts/check_replay_parity.py. KNOWN-FP = a sensor-fault row predicted as a shock (row 18), a real mismatch.
  {
    int match = 0, known_fp = 0, other = 0, a_tp = 0, a_fp = 0, a_fn = 0;
    slog("[REPLAY] begin n=%d model=%s", TEST_DATA_N, EDGE_MODEL_VERSION);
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
      slog("[REPLAY] i=%d seq=%u class=%u shock=%u fault=%u pred=%d expect=%d %s rule=%d alarm=%s [M]",
           i, (unsigned)r.seq_id, (unsigned)r.edge_class, (unsigned)r.shock_label, (unsigned)r.fault_type, pred, expect,
           status, (int)rule, trig ? shock_trigger_name(trig) : "none");
      vTaskDelay(pdMS_TO_TICKS(5));
    }
    slog("[REPLAY] end model match=%d known_fp=%d mismatch=%d n=%d | alarm rule OR model tp=%d fp=%d fn=%d [M]",
         match, known_fp, other, TEST_DATA_N, a_tp, a_fp, a_fn);
  }
  for (;;) vTaskDelay(pdMS_TO_TICKS(1000));
#else
  static WindowMsg w;
  static char b[MQTT_BUF - 64];
  uint32_t telSeq = 0, lastShockMs = 0; int nWin = 0;
  static SpectrumAcc acc;                                 // contract v3: spectra of the telemetry's windows
  spectrum_reset(acc);
  uint8_t telFlags = 0;                                   // contract v3: OR of the window flags
  for (;;) {
    if (xQueueReceive(qWin, &w, portMAX_DELAY) != pdTRUE) continue;
    trace(TR_PROC, 1);
    uint32_t t0 = micros();
    EdgeFeatures f = compute_features(w.x, &acc);
    uint32_t dt = micros() - t0; gInferUs = dt; if (dt > gInferMaxUs) gInferMaxUs = dt;   // [I] simulator timing

    // D1: Edge shock model inference (model_edge.h). Jalon 3 option B: it takes part in the alarm (shock_decision below).
    const float feat4[EDGE_MODEL_N_FEATURES] = {f.rms_g, f.peak_g, f.crest, f.f_hz};
    const int modelPred = edge_model_predict(feat4);

    EnvReading e;
    xSemaphoreTake(envMutex, portMAX_DELAY); e = gEnv; xSemaphoreGive(envMutex);
    ModelParams p;
    portENTER_CRITICAL(&paramsMux); p = gParams; portEXIT_CRITICAL(&paramsMux);

    uint8_t flags = f.flags | w.flags | env_flags(e, CRACK_RAIL_ADC) | (SIM_ENABLED ? FLAG_SYNTHETIC : 0) | (clockSynced() ? 0 : FLAG_NO_CLOCK);
    const bool shockInt = shock_rule(f.peak_g, p.shock_g);          // integer decision (edge_logic.h)
    { volatile float pk = f.peak_g, th = p.shock_g;                 // diagnostic only: the plain float compare
      if ((pk >= th) != shockInt) {
        static uint32_t nMismatch = 0;
        slog("[WARN] float compare disagrees with shock_rule: peak_g=%.5f shock_g=%.3f float=%d int=%d (n=%lu)",
             f.peak_g, p.shock_g, (int)(pk >= th), (int)shockInt, (unsigned long)++nMismatch);
      } }
    // Alarm = rule OR model on a valid window (edge_logic.h shock_decision, results_edge_decision_v2.md).
    const uint8_t trig = shock_decision(!(w.flags & FLAG_MPU_ERR) && features_finite(feat4), shockInt, modelPred);
    if (trig != SHOCK_TRIG_NONE) {
      flags |= FLAG_SHOCK;
      alarmOn();                                          // local alarm first, network second (IT-7)
      uint32_t lat = micros() - w.t_ready_us; gLastAlarmLatencyUs = lat;
      if (millis() - lastShockMs > ALARM_COOLDOWN_MS || lastShockMs == 0) {
        lastShockMs = millis();
        raiseAlert("shock", f.peak_g, p.shock_g, lat, flags, shock_trigger_name(trig));
        slog("[SHOCK] win=%lu trigger=%s peak_g=%.4f shock_g=%.3f rule=%d model=%d buzzer latency=%lu us [I]",
             (unsigned long)w.index, shock_trigger_name(trig), f.peak_g, p.shock_g, (int)shockInt, modelPred, (unsigned long)lat);
      }
    }
    telFlags |= flags;
    if (++nWin >= p.telemetry_every_n_windows) {
      const float fTel = (f.crest == 0.0f) ? 0.0f : spectrum_f_hz(acc);   // degenerate last window: f_hz = 0
      if (fTel == 0.0f && f.crest != 0.0f) telFlags |= FLAG_PEAK_OOR;    // mean spectrum outside the band (B3/P6)
      TelemetryIn m{NODE_ID, BLDG, FW_VERSION, telSeq++, nowMs(), f.rms_g, f.peak_g, f.crest, fTel, e, telFlags,
                    (uint16_t)nWin, gOverflow, 0.0f, SIM_A_RMS_G};
#if SIM_ENABLED
      SimVibration s; s.init(SIM_F0_HZ, SIM_ALPHA_PCT_PER_C, SIM_T_REF_C, SIM_A_RMS_G, SIM_NOISE_RMS_G, FEAT_FS_HZ, 1);
      m.f_sim_hz = s.f_sim(w.t_c, w.d);
#endif
      if (build_telemetry(b, sizeof b, m) > 0) queueMsg(MSG_TELEMETRY, m.seq, b);
      slog("[TEL] seq=%lu rms=%.5f peak=%.4f crest=%.3f f_hz=%.4f (f_sim=%.4f) T=%.1f crack=%.3f d=%.3f flags=%u infer=%lu us model=%d [M]",
           (unsigned long)m.seq, f.rms_g, f.peak_g, f.crest, fTel, m.f_sim_hz, e.t_c, e.crack_mm, e.d, telFlags, (unsigned long)dt, modelPred);
      nWin = 0; telFlags = 0; spectrum_reset(acc);
    }
    trace(TR_PROC, 0);
  }
#endif
}

// ---------------------------------------------------------------- env task (prio 1, core 0)
static void taskEnv(void*) {
  DHTesp dht;
  dht.setup(PIN_DHT, DHTesp::DHT22);
  float prevCrack = 0; bool prevOk = false; uint32_t lastJumpMs = 0;
  TickType_t wake = xTaskGetTickCount();
  for (;;) {
    trace(TR_ENV, 1);
    TempAndHumidity th = dht.getTempAndHumidity();
    EnvReading e;
    e.dht_ok = dht_valid(dht.getStatus() == DHTesp::ERROR_NONE, th.temperature, th.humidity);
    e.t_c = th.temperature; e.rh = th.humidity;
    e.crack_raw = analogRead(PIN_CRACK);
    e.crack_mm = adc_to_mm(e.crack_raw, CRACK_RANGE_MM);
    e.d = SIM_D_MAX * analogRead(PIN_DAMAGE) / 4095.0f;
    xSemaphoreTake(envMutex, portMAX_DELAY); gEnv = e; xSemaphoreGive(envMutex);

    bool ok = !crack_out_of_range(e.crack_raw, CRACK_RAIL_ADC);
    float delta, jump;
    portENTER_CRITICAL(&paramsMux); jump = gParams.crack_jump_mm; portEXIT_CRITICAL(&paramsMux);
    if (crack_jump_rule(prevCrack, prevOk, e.crack_mm, ok, jump, &delta) && millis() - lastJumpMs > ALARM_COOLDOWN_MS) {
      lastJumpMs = millis();
      alarmOn();
      uint8_t fl = env_flags(e, CRACK_RAIL_ADC) | (SIM_ENABLED ? FLAG_SYNTHETIC : 0) | (clockSynced() ? 0 : FLAG_NO_CLOCK);
      raiseAlert("crack_jump", delta, jump, 0, fl);
      slog("[CRACK] jump %.3f mm (%.3f -> %.3f) >= %.2f", delta, prevCrack, e.crack_mm, jump);
    }
    prevCrack = e.crack_mm; prevOk = ok;
    trace(TR_ENV, 0);
    vTaskDelayUntil(&wake, pdMS_TO_TICKS(ENV_PERIOD_MS));
  }
}

// ---------------------------------------------------------------- comm task (prio 2, core 0): only MQTT user
static WiFiClient net;
static MQTTClient mqtt(MQTT_BUF);
static char clientId[40];

static void onMqttMessage(String& topic, String& payload) {
  slog("[RX] %s %s", topic.c_str(), payload.c_str());
  if (!topic.endsWith("/cmd/model") || payload.length() == 0) return;
  ModelParams cur, next; char ver[24], running[24]; const char* why;
  portENTER_CRITICAL(&paramsMux); cur = gParams; memcpy(running, gModelVersion, sizeof running); portEXIT_CRITICAL(&paramsMux);
  if (parse_cmd_model(payload.c_str(), running, cur, &next, ver, sizeof ver, &why)) {
    portENTER_CRITICAL(&paramsMux); gParams = next; memcpy(gModelVersion, ver, sizeof gModelVersion); portEXIT_CRITICAL(&paramsMux);
    slog("[CMD] applied %s shock_g=%.3f crack_jump_mm=%.2f n_win=%d", ver, next.shock_g, next.crack_jump_mm, next.telemetry_every_n_windows);
    gStatusDirty = true;                                  // status.model = ver, sent by the comm loop (not from this callback)
  } else {
    slog("[CMD] rejected: %s", why);
  }
}

static bool mqttConnect() {
  char b[200];
  build_status(b, sizeof b, NODE_ID, false, "", "", 0);
  mqtt.setWill(TOPIC_PREFIX "status", b, true, 1);
  mqtt.setKeepAlive(MQTT_KEEPALIVE_S);
  mqtt.setCleanSession(true);
  mqtt.setTimeout(3000);
#if defined(MODE_LOCAL)
  bool ok = mqtt.connect(clientId, MQTT_USER, MQTT_PASS);
#else
  bool ok = mqtt.connect(clientId);
#endif
  if (!ok) {
    slog("MQTT connect failed host=%s lastError=%d returnCode=%d", MQTT_HOST, (int)mqtt.lastError(), (int)mqtt.returnCode());
    return false;
  }
  char model[24];
  portENTER_CRITICAL(&paramsMux); memcpy(model, gModelVersion, sizeof model); portEXIT_CRITICAL(&paramsMux);
  build_status(b, sizeof b, NODE_ID, true, FW_VERSION, model, nowMs());
  bool st = mqtt.publish(TOPIC_PREFIX "status", b, true, 1);
  bool sub = mqtt.subscribe(TOPIC_PREFIX "cmd/model", 1);
  slog("MQTT connected host=%s id=%s status_ok=%d sub_ok=%d", MQTT_HOST, clientId, st, sub);
  return true;
}

static void printStats() {
  uint32_t n = gJitN;
  slog("[STATS] uptime=%lus jitter n=%lu mean=%.1f min=%lu max=%lu us | missed_ticks=%lu overflow=%lu msg_dropped=%lu | "
       "infer last=%lu max=%lu us | alarm latency=%lu us | stack free acq=%u proc=%u comm=%u env=%u B | heap=%u | mqtt=%d",
       millis() / 1000, (unsigned long)n, n ? (double)gJitSum / n : 0.0, (unsigned long)(n ? gJitMin : 0), (unsigned long)gJitMax,
       (unsigned long)gMissedTicks, (unsigned long)gOverflow, (unsigned long)gMsgDropped, (unsigned long)gInferUs,
       (unsigned long)gInferMaxUs, (unsigned long)gLastAlarmLatencyUs,
       // ESP-IDF FreeRTOS counts stack in bytes, like the sizes in config.h: no x4 (the 6 Dec 2026 Wokwi logs still show x4)
       (unsigned)uxTaskGetStackHighWaterMark(hAcq), (unsigned)uxTaskGetStackHighWaterMark(hProc),
       (unsigned)uxTaskGetStackHighWaterMark(hComm), (unsigned)uxTaskGetStackHighWaterMark(hEnv), ESP.getFreeHeap(), (int)gMqttUp);
}

static void dumpTrace() {
  int n = gTraceN; gTraceN = -1;
  slog("[TR] begin n=%d (us task start) tasks: 0 acq 1 proc 2 comm 3 env", n);
  for (int i = 0; i < n; i++) slog("[TR] %lu %u %u", (unsigned long)gTrace[i].us, gTrace[i].task, gTrace[i].start);
  slog("[TR] end");
}

static void handleSerial() {
  static uint32_t traceStart = 0;
  static bool autoTrace = false;   // one automatic capture at 65 s, so no serial input is needed
  if (!autoTrace && millis() > 65000 && gTraceN < 0) { autoTrace = true; printStats(); traceStart = millis(); gTraceN = 0; slog("[TR] capturing 2 s (auto at 65 s)"); }
  if (gTraceN >= 0 && millis() - traceStart > 2000) dumpTrace();
  while (Serial.available()) {
    char c = Serial.read();
    if (c == 't') { raiseAlert("test", 0, 0, 0, SIM_ENABLED ? FLAG_SYNTHETIC : 0); slog("[CMD] test alert queued"); }
    else if (c == 's') printStats();
    else if (c == 'c' && gTraceN < 0) { traceStart = millis(); gTraceN = 0; slog("[TR] capturing 2 s"); }
  }
}

static void taskComm(void*) {
  uint32_t backoff = 1000, nextTry = 0, lastStats = 0;
  uint64_t mac = ESP.getEfuseMac();
  // P26 (B3): random suffix so two copies of the Wokwi project do not kick each other off the broker.
  snprintf(clientId, sizeof clientId, "equipe21-%s-%04X-%04X", NODE_ID,
           (unsigned)(mac >> 32) & 0xFFFF, (unsigned)esp_random() & 0xFFFF);
  WiFi.mode(WIFI_STA);
#ifdef WIFI_CHANNEL
  WiFi.begin(WIFI_SSID, WIFI_PASS, WIFI_CHANNEL);
#else
  WiFi.begin(WIFI_SSID, WIFI_PASS);
#endif
  while (WiFi.status() != WL_CONNECTED) { vTaskDelay(pdMS_TO_TICKS(100)); trace(TR_COMM, 1); handleSerial(); trace(TR_COMM, 0); }
  slog("WiFi OK ip=%s", WiFi.localIP().toString().c_str());
  configTime(0, 0, "pool.ntp.org", "time.google.com");
  mqtt.begin(MQTT_HOST, MQTT_PORT, net);
  mqtt.onMessage(onMqttMessage);
  for (;;) {
    trace(TR_COMM, 1);
    if (WiFi.status() == WL_CONNECTED && !mqtt.connected() && millis() >= nextTry) {
      gMqttUp = false;
      if (mqttConnect()) { backoff = 1000; gMqttUp = true; }
      else { nextTry = millis() + backoff; backoff = backoff * 2 > 30000 ? 30000 : backoff * 2; }   // exponential backoff
    }
    mqtt.loop();
    if (gStatusDirty && mqtt.connected()) {               // D9: status.model shows the applied version
      gStatusDirty = false;
      char sb[200], model[24];
      portENTER_CRITICAL(&paramsMux); memcpy(model, gModelVersion, sizeof model); portEXIT_CRITICAL(&paramsMux);
      build_status(sb, sizeof sb, NODE_ID, true, FW_VERSION, model, nowMs());
      bool ok = mqtt.publish(TOPIC_PREFIX "status", sb, true, 1);
      slog("[CMD] status re-published model=%s ok=%d", model, ok);
    }
    OutMsg m;
    trace(TR_COMM, 0);
    if (xQueueReceive(qMsg, &m, pdMS_TO_TICKS(50)) == pdTRUE) {
      trace(TR_COMM, 1);
      if (m.kind == MSG_ALERT) {
        uint32_t t0 = millis();
        // P29 (B3): one line on the first attempt, then only the final result.
        if (m.attempts == 0) slog("[ALERT q1] seq=%lu first attempt [I]", (unsigned long)m.seq);
        bool ok = mqtt.connected() && mqtt.publish(TOPIC_PREFIX "alert", m.payload, false, 1);   // true only after PUBACK
        m.attempts++;
        if (ok) {
          slog("[ALERT q1] seq=%lu delivered after %u attempt(s) rtt=%lu ms [I]",
               (unsigned long)m.seq, (unsigned)m.attempts, (unsigned long)(millis() - t0));
        } else if (uxQueueSpacesAvailable(qMsg) > 2) {
          xQueueSendToFront(qMsg, &m, 0);   // keep the alert for later
        } else {
          slog("[ALERT q1] seq=%lu FINAL FAIL: dropped after %u attempt(s) [I]",
               (unsigned long)m.seq, (unsigned)m.attempts);
        }
        if (!ok) vTaskDelay(pdMS_TO_TICKS(500));
      } else if (mqtt.connected()) {
        mqtt.publish(TOPIC_PREFIX "telemetry", m.payload, false, 0);
      }
      trace(TR_COMM, 0);
    }
    handleSerial();
    if (millis() - lastStats > 60000) { lastStats = millis(); printStats(); }
  }
}

// ---------------------------------------------------------------- setup
void setup() {
  Serial.begin(115200);
  logMutex = xSemaphoreCreateMutex();
  envMutex = xSemaphoreCreateMutex();
  pinMode(PIN_LED, OUTPUT); pinMode(PIN_BUZZER, OUTPUT);
  analogReadResolution(12);
  Wire.begin(PIN_SDA, PIN_SCL, 400000);
  slog("InfraSense %s node=%s bldg=%s mode=%s sim=%d", FW_VERSION, NODE_ID, BLDG,
#if defined(MODE_LOCAL)
       "LOCAL",
#else
       "PUBLIC",
#endif
       SIM_ENABLED);
  slog("MPU6050 %s", mpuInit() ? "OK" : "NOT FOUND (flag bit 0 on every window)");
  {                                                       // D1: Edge model inference time alone (the [TEL] infer= is the features)
    const float x[EDGE_MODEL_N_FEATURES] = {0.005f, 0.012f, 2.4f, 6.84f};
    volatile int sink = 0; const int N = 1000;
    uint32_t t0 = micros();
    for (int i = 0; i < N; i++) sink += edge_model_predict(x);
    uint32_t us = micros() - t0;
    slog("[MODEL] %s inference: %lu us for %d calls, %.2f us per call [I]", EDGE_MODEL_VERSION, (unsigned long)us, N, us / (float)N);
  }

#ifdef IT8_REPLAY
  slog("IT8 begin n=%d md5=%s", IT8_N, IT8_VECTORS_MD5);
  for (int i = 0; i < IT8_N; i++) {
    uint32_t t0 = micros();
    EdgeFeatures f = compute_features(IT8_VECTORS[i].x);
    uint32_t us = micros() - t0;
    slog("IT8 {\"file\":\"%s\",\"name\":\"%s\",\"rms_g\":%.9g,\"peak_g\":%.9g,\"crest\":%.9g,\"f_hz\":%.9g,\"us\":%lu}",
         IT8_VECTORS[i].file, IT8_VECTORS[i].name, f.rms_g, f.peak_g, f.crest, f.f_hz, (unsigned long)us);
  }
  slog("IT8 end: python 02_Code_Source/scripts/it8_serial_check.py <serial capture>");
#endif

  qWin = xQueueCreate(Q_WIN_LEN, sizeof(WindowMsg));
  qMsg = xQueueCreate(Q_MSG_LEN, sizeof(OutMsg));
  alarmOffTimer = xTimerCreate("alarmOff", pdMS_TO_TICKS(ALARM_HOLD_MS), pdFALSE, nullptr, alarmOff);

  xTaskCreatePinnedToCore(taskEnv, "env", STACK_ENV, nullptr, PRIO_ENV, &hEnv, 0);
  xTaskCreatePinnedToCore(taskComm, "comm", STACK_COMM, nullptr, PRIO_COMM, &hComm, 0);
  xTaskCreatePinnedToCore(taskProc, "proc", STACK_PROC, nullptr, PRIO_PROC, &hProc, 1);
  xTaskCreatePinnedToCore(taskAcq, "acq", STACK_ACQ, nullptr, PRIO_ACQ, &hAcq, 1);

  // 100 Hz hardware timer, attached from setup() = core 1 (same core as acq)
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  timer = timerBegin(1000000);                       // 1 MHz tick
  timerAttachInterrupt(timer, &onTimer);
  timerAlarm(timer, (uint64_t)(1000000.0 / FEAT_FS_HZ), true, 0);
#else
  timer = timerBegin(0, 80, true);                   // 80 MHz / 80 = 1 MHz tick
  timerAttachInterrupt(timer, &onTimer, true);
  timerAlarmWrite(timer, (uint64_t)(1000000.0 / FEAT_FS_HZ), true);
  timerAlarmEnable(timer);
#endif
  slog("tasks started: acq(4,c1) proc(3,c1) comm(2,c0) env(1,c0), timer %d Hz, window %d, telemetry every %d windows",
       (int)FEAT_FS_HZ, FEAT_N, TELEMETRY_EVERY_N_WINDOWS);
}

void loop() { vTaskDelete(nullptr); }   // all work is in the FreeRTOS tasks
