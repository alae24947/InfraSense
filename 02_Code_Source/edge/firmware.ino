/*
  InfraSense - ESP32 Edge firmware
  Target: ESP32 DevKit C V4 / Wokwi, Arduino-ESP32 core 3.x

  Three FreeRTOS tasks:
    1) acquisitionTask (highest priority): timer-notified 100 Hz sensor sampling.
    2) processingTask: window preprocessing, features, threshold alarm.
    3) communicationTask: Wi-Fi, MQTT, JSON, reconnect, command subscription.

  IMPORTANT:
  - params.json v2 explicitly says smoothing_before_features=false.
    Therefore this firmware does NOT smooth the feature input.
  - Mean removal is applied inside computeFeatures(), matching Alae's features.py.
  - FFT uses symmetric Hann (N-1) ONLY for FFT; RMS/peak/crest use mean-removed raw x.
  - MQTT QoS1 is implemented with ArduinoMqttClient, not PubSubClient.
*/

// ts_ms is epoch milliseconds (~1.79e12) and must stay 64-bit even on a
// 32-bit MCU. ArduinoJson defaults to 32-bit integers on ESP32.
#define ARDUINOJSON_USE_LONG_LONG 1

#include <Arduino.h>
#include <Wire.h>
#include <WiFi.h>
#include <time.h>
#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>
#include <DHT.h>
#include <ArduinoMqttClient.h>
#include <ArduinoJson.h>
#include "config.h"

#if !defined(ARDUINO_ARCH_ESP32)
#error "This firmware requires an ESP32 board."
#endif

// ---------- Hardware / network objects ----------
Adafruit_MPU6050 mpu;
DHT dht(DHT_PIN, DHT22);
WiFiClient wifiClient;
MqttClient mqttClient(wifiClient);
hw_timer_t *sampleTimer = nullptr;

// ---------- MQTT topics ----------
static const char TOPIC_PREFIX[] = "m2i2a/equipe21/" BUILDING_ID "/";
static char topicTelemetry[96];
static char topicAlert[96];
static char topicStatus[96];
static char topicCommand[96];

// ---------- Contract flags ----------
enum SensorFlags : uint8_t {
  FLAG_DHT_ERROR       = 1 << 0,
  FLAG_MPU_ERROR       = 1 << 1,
  FLAG_CRACK_RANGE     = 1 << 2,
  FLAG_OUTLIER_REPLACE = 1 << 3,
  FLAG_TIME_UNSYNC     = 1 << 4
};

// ---------- Data structures passed through queues ----------
struct RawWindow {
  float ax[WINDOW_SAMPLES];       // acceleration in g, x axis
  float crack[WINDOW_SAMPLES];    // potentiometer converted to mm
  uint32_t firstSampleUs;
  uint32_t lastSampleUs;
  uint32_t maxGapUs;        // largest gap between two consecutive samples in this window
  uint32_t ticksAtEnd;      // timer interrupts counted since start
  uint32_t elapsedUsAtEnd;  // time since the timer was started
  uint8_t flags;
  bool mpuReady;
};

struct FeatureSet {
  double rms_g;
  double peak_g;
  double crest;
  double f_hz;
};

struct TelemetryPacket {
  uint32_t seq;
  uint64_t ts_ms;
  float t_c;
  float rh;
  float crack_mm;
  FeatureSet f;
  uint8_t shock;
  uint8_t flags;
  char event[16];                 // empty unless alert
  float score;
  uint32_t local_alarm_ms;
};

// ---------- FreeRTOS objects ----------
QueueHandle_t rawWindowQueue = nullptr;
QueueHandle_t telemetryQueue = nullptr;
SemaphoreHandle_t configMutex = nullptr;
TaskHandle_t acquisitionTaskHandle = nullptr;

// ---------- Shared state ----------
volatile uint32_t timerTicks = 0;
uint32_t timerStartUs = 0;
volatile bool forceShock = false;
volatile bool forceMpuFault = false;
volatile bool forceCrackFault = false;
volatile bool mpuAvailable = false;

double g_shockThreshold = SHOCK_PEAK_THRESHOLD_G;
double g_crackJumpThreshold = CRACK_JUMP_THRESHOLD_MM;

float lastValidTemp = 20.0f;
float lastValidHumidity = 50.0f;
float lastValidAx = 0.0f;
float lastValidCrack = 0.0f;
bool haveValidDht = false;
bool haveValidMpu = false;
bool haveValidCrack = false;

uint32_t sequenceNumber = 0;
uint32_t lastBuzzerOnMs = 0;
uint32_t acquisitionOverruns = 0;
uint32_t droppedRawWindows = 0;
uint32_t lastAcquisitionDurationUs = 0;
uint32_t maxAcquisitionDurationUs = 0;

static double fftReal[WINDOW_SAMPLES];
static double fftImag[WINDOW_SAMPLES];

// Scratch slot used only by acquisitionTask when rawWindowQueue is full.
// The oldest window is removed and the newest one is kept.
static RawWindow droppedWindow;

// ---------- Timer ISR ----------
void ARDUINO_ISR_ATTR onSampleTimer() {
  timerTicks++;
  BaseType_t higherPriorityTaskWoken = pdFALSE;
  if (acquisitionTaskHandle != nullptr) {
    vTaskNotifyGiveFromISR(acquisitionTaskHandle, &higherPriorityTaskWoken);
  }
  if (higherPriorityTaskWoken == pdTRUE) {
    portYIELD_FROM_ISR();
  }
}

// ---------- Helpers ----------
static inline bool isFiniteFloat(float x) {
  return isfinite(x);
}

uint64_t makeTimestampMs(uint8_t &flags) {
  time_t now = time(nullptr);
  // 2023-01-01 UTC threshold: distinguish real epoch from unset clock.
  if (now > 1672531200) {
    return (uint64_t)now * 1000ULL;
  }
  flags |= FLAG_TIME_UNSYNC;
  return (uint64_t)millis();
}

float readCrackMm(uint8_t &flags) {
  if (forceCrackFault) {
    flags |= FLAG_CRACK_RANGE;
    return haveValidCrack ? lastValidCrack : 0.0f;
  }

  int raw = analogRead(POT_PIN);
  float mm = ((float)raw / POT_ADC_MAX) * CRACK_MAX_MM;

  if (!isFiniteFloat(mm) || mm < 0.0f || mm > CRACK_MAX_MM) {
    flags |= FLAG_CRACK_RANGE;
    return haveValidCrack ? lastValidCrack : 0.0f;
  }

  lastValidCrack = mm;
  haveValidCrack = true;
  return mm;
}

// ---------- DHT22: read on core 0 so it can never stall the 100 Hz sampling ----------
// The DHT library disables interrupts while it reads, and a failed read can take
// hundreds of ms. On core 1 that stopped the 100 Hz timer interrupt (lost ticks),
// so the sensor is read by its own low-priority task on core 0. The processing
// task only copies the latest valid values.
// A single failed read is common, but the contract requires flag bit 0 on any
// invalid DHT22 value. Each invalid read is therefore latched and reported in
// the next processed window; DHT_FAIL_STREAK_LIMIT only slows down retries and
// keeps bit 0 set while the sensor is persistently failing.
#ifndef DHT_FAIL_STREAK_LIMIT
#define DHT_FAIL_STREAK_LIMIT 3
#endif
static uint8_t dhtFailStreak = 0;
static bool dhtErrorLatched = false;
static portMUX_TYPE envMux = portMUX_INITIALIZER_UNLOCKED;

void dhtTask(void *parameter) {
  vTaskDelay(pdMS_TO_TICKS(2000));            // DHT22 needs ~2 s after power-up
  for (;;) {
    float t = dht.readTemperature();
    float h = dht.readHumidity();

    bool bad = !isFiniteFloat(t) || !isFiniteFloat(h) || t < -40.0f || t > 80.0f ||
               h < 0.0f || h > 100.0f;

    uint8_t streak;
    portENTER_CRITICAL(&envMux);
    if (bad) {
      if (dhtFailStreak < 255) dhtFailStreak++;
      dhtErrorLatched = true;   // contract: any invalid read must raise bit 0
    } else {
      dhtFailStreak = 0;
      lastValidTemp = t;
      lastValidHumidity = h;
      haveValidDht = true;
    }
    streak = dhtFailStreak;
    portEXIT_CRITICAL(&envMux);

    // While the sensor keeps failing, read it less often.
    vTaskDelay(pdMS_TO_TICKS(streak >= DHT_FAIL_STREAK_LIMIT ? 10000 : 2500));
  }
}

void readEnvironment(float &temperature, float &humidity, uint8_t &flags) {
  float t, h;
  bool valid;
  uint8_t streak;
  bool errorLatched;
  portENTER_CRITICAL(&envMux);
  t = lastValidTemp;
  h = lastValidHumidity;
  valid = haveValidDht;
  streak = dhtFailStreak;
  errorLatched = dhtErrorLatched;
  dhtErrorLatched = false;          // report each invalid read once
  portEXIT_CRITICAL(&envMux);

  if (errorLatched || !valid || streak >= DHT_FAIL_STREAK_LIMIT) {
    flags |= FLAG_DHT_ERROR;
  }
  temperature = valid ? t : 20.0f;
  humidity = valid ? h : 50.0f;
}

bool readAccelerationX(float &ax, uint8_t &flags) {
  if (forceMpuFault || !mpuAvailable) {
    flags |= FLAG_MPU_ERROR;
    ax = haveValidMpu ? lastValidAx : 0.0f;
    return false;
  }

  sensors_event_t accel, gyro, temp;
  mpu.getEvent(&accel, &gyro, &temp);
  float measured = accel.acceleration.x / 9.80665f;  // m/s^2 -> g

  if (!isFiniteFloat(measured) || fabsf(measured) > MPU_OUTLIER_MAX_G) {
    flags |= FLAG_MPU_ERROR;
    flags |= FLAG_OUTLIER_REPLACE;
    ax = haveValidMpu ? lastValidAx : 0.0f;
    return false;
  }

  lastValidAx = measured;
  haveValidMpu = true;
  ax = measured;
  return true;
}

// ---------- Feature extraction: exact parity with features.py ----------
// ===== BEGIN FEATURE PARITY BLOCK (extracted by test/feature_parity_check.py) =====
void fftRadix2(double *real, double *imag, int n) {
  // Bit-reversal permutation.
  int j = 0;
  for (int i = 1; i < n; ++i) {
    int bit = n >> 1;
    while (j & bit) {
      j ^= bit;
      bit >>= 1;
    }
    j ^= bit;
    if (i < j) {
      double tr = real[i]; real[i] = real[j]; real[j] = tr;
      double ti = imag[i]; imag[i] = imag[j]; imag[j] = ti;
    }
  }

  // Iterative Cooley-Tukey FFT.
  for (int len = 2; len <= n; len <<= 1) {
    const double angle = -2.0 * PI / (double)len;
    const double wLenR = cos(angle);
    const double wLenI = sin(angle);

    for (int i = 0; i < n; i += len) {
      double wr = 1.0;
      double wi = 0.0;
      for (int k = 0; k < len / 2; ++k) {
        int u = i + k;
        int v = i + k + len / 2;

        double vr = real[v] * wr - imag[v] * wi;
        double vi = real[v] * wi + imag[v] * wr;

        real[v] = real[u] - vr;
        imag[v] = imag[u] - vi;
        real[u] += vr;
        imag[u] += vi;

        double nextWr = wr * wLenR - wi * wLenI;
        wi = wr * wLenI + wi * wLenR;
        wr = nextWr;
      }
    }
  }
}

FeatureSet computeFeatures(const float *input, int n, double fs) {
  FeatureSet out = {0.0, 0.0, 0.0, 0.0};
  if (n != WINDOW_SAMPLES || fs <= 0.0) return out;

  // Mean removal first. No smoothing: params.json v2 says false.
  double mean = 0.0;
  for (int i = 0; i < n; ++i) mean += (double)input[i];
  mean /= (double)n;

  double sumSquares = 0.0;
  double peak = 0.0;

  for (int i = 0; i < n; ++i) {
    double x = (double)input[i] - mean;
    sumSquares += x * x;
    double a = fabs(x);
    if (a > peak) peak = a;

    // Symmetric Hann: denominator N-1. FFT input only.
    double w = 0.5 * (1.0 - cos(2.0 * PI * (double)i / (double)(n - 1)));
    fftReal[i] = x * w;
    fftImag[i] = 0.0;
  }

  double rms = sqrt(sumSquares / (double)n);
  out.rms_g = rms;
  out.peak_g = peak;

  if (rms < MIN_RMS_G) {
    out.crest = 0.0;
    out.f_hz = 0.0;
    return out;
  }

  out.crest = peak / rms;

  fftRadix2(fftReal, fftImag, n);

  // Match np.fft.rfftfreq and inclusive [1, 20] Hz band.
  int firstBin = (int)ceil(FFT_MIN_HZ * (double)n / fs);
  int lastBin = (int)floor(FFT_MAX_HZ * (double)n / fs);
  if (firstBin < 1) firstBin = 1;
  if (lastBin > n / 2) lastBin = n / 2;

  int bestBin = -1;
  double bestMag = -1.0;
  for (int k = firstBin; k <= lastBin; ++k) {
    double mag = hypot(fftReal[k], fftImag[k]);
    if (mag > bestMag) {
      bestMag = mag;
      bestBin = k;
    }
  }

  if (bestBin <= 0 || bestBin >= n / 2) {
    out.f_hz = 0.0;
    return out;
  }

  double a = hypot(fftReal[bestBin - 1], fftImag[bestBin - 1]);
  double b = hypot(fftReal[bestBin], fftImag[bestBin]);
  double c = hypot(fftReal[bestBin + 1], fftImag[bestBin + 1]);

  double delta = 0.0;
  if (a > 0.0 && b > 0.0 && c > 0.0) {
    a = log(a);
    b = log(b);
    c = log(c);
    double denominator = a - 2.0 * b + c;
    if (denominator != 0.0) {
      delta = 0.5 * (a - c) / denominator;
    }
  }

  out.f_hz = ((double)bestBin + delta) * fs / (double)n;
  return out;
}
// ===== END FEATURE PARITY BLOCK =====

// ---------- Local alarm ----------
// A buzzer needs an audio-frequency square wave (tone), not a constant HIGH.
#ifndef BUZZER_FREQ_HZ
#define BUZZER_FREQ_HZ 2000
#endif
volatile bool buzzerActive = false;

void activateBuzzer() {
  tone(BUZZER_PIN, BUZZER_FREQ_HZ);
  lastBuzzerOnMs = millis();
  buzzerActive = true;
}

void serviceBuzzer() {
  if (buzzerActive && (uint32_t)(millis() - lastBuzzerOnMs) >= BUZZER_ON_MS) {
    noTone(BUZZER_PIN);
    pinMode(BUZZER_PIN, OUTPUT);
    digitalWrite(BUZZER_PIN, LOW);
    buzzerActive = false;
  }
}

// ---------- MQTT JSON helpers ----------
bool publishJson(const char *topic, JsonDocument &doc, uint8_t qos, bool retained) {
  if (!mqttClient.connected()) return false;

  char payload[512];
  size_t length = serializeJson(doc, payload, sizeof(payload));
  if (length == 0 || length >= sizeof(payload)) return false;

  if (!mqttClient.beginMessage(topic, (unsigned long)length, retained, qos)) {
    return false;
  }
  mqttClient.write((const uint8_t *)payload, length);
  return mqttClient.endMessage();
}

void publishStatus(const char *status) {
  if (!mqttClient.connected()) return;
  mqttClient.beginMessage(topicStatus, true, 1);
  mqttClient.print(status);
  mqttClient.endMessage();
}

void onMqttMessage(int messageSize) {
  String topic = mqttClient.messageTopic();
  String body;
  while (mqttClient.available()) body += (char)mqttClient.read();

  if (topic != String(topicCommand)) return;

  StaticJsonDocument<512> doc;
  DeserializationError err = deserializeJson(doc, body);
  if (err || doc["schema"] != 1 || !doc["params"].is<JsonObject>()) {
    Serial.println("[MQTT] Invalid cmd/model payload");
    return;
  }

  JsonObject params = doc["params"];
  if (xSemaphoreTake(configMutex, pdMS_TO_TICKS(50)) == pdTRUE) {
    if (params["shock_peak_threshold_g"].is<double>()) {
      g_shockThreshold = params["shock_peak_threshold_g"].as<double>();
    }
    if (params["crack_jump_threshold_mm"].is<double>()) {
      g_crackJumpThreshold = params["crack_jump_threshold_mm"].as<double>();
    }
    xSemaphoreGive(configMutex);
    Serial.printf("[MQTT] Model parameters updated: shock=%.4f crack=%.3f\n",
                  g_shockThreshold, g_crackJumpThreshold);
  }
}

// ---------- Wi-Fi: NON-blocking manager (never stalls the queue consumer) ----------
void serviceWiFi() {
  static bool started = false;
  static bool wasConnected = false;
  static uint32_t attemptStartMs = 0;
  static uint32_t nextAttemptMs = 0;

  if (WiFi.status() == WL_CONNECTED) {
    if (!wasConnected) {
      wasConnected = true;
      Serial.print("[WiFi] IP: ");
      Serial.println(WiFi.localIP());
      configTime(0, 0, NTP_SERVER_1, NTP_SERVER_2);
    }
    started = false;
    return;
  }

  if (wasConnected) {
    wasConnected = false;
    Serial.println("[WiFi] Connection lost");
  }

  uint32_t now = millis();
  if (!started) {
    if ((int32_t)(now - nextAttemptMs) < 0) return;   // short pause between attempts
    Serial.printf("[WiFi] Connecting to %s\n", WIFI_SSID);
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD, WIFI_CHANNEL);
    attemptStartMs = now;
    started = true;
  } else if (now - attemptStartMs > 20000) {
    Serial.printf("[WiFi] Attempt timed out (status=%d); retrying\n", (int)WiFi.status());
    WiFi.disconnect(true);
    started = false;
    nextAttemptMs = now + 1000;
  }
}

// True only when a real broker host has been put in config.h.
static bool mqttHostConfigured() {
  return strlen(MQTT_HOST) > 0 && strstr(MQTT_HOST, "REPLACE_WITH") == nullptr;
}

bool connectMqtt() {
  if (mqttClient.connected()) return true;
  if (WiFi.status() != WL_CONNECTED) return false;

  // Configure the retained QoS 1 Last Will BEFORE connecting.
  mqttClient.setId("infra-" BUILDING_ID "-" NODE_ID);
  mqttClient.setKeepAliveInterval(30);
  mqttClient.setConnectionTimeout(3000);

  mqttClient.beginWill(topicStatus, true, 1);
  mqttClient.print("offline");
  mqttClient.endWill();

  bool connected;
  if (strlen(MQTT_USERNAME) > 0) {
    mqttClient.setUsernamePassword(MQTT_USERNAME, MQTT_PASSWORD);
    connected = mqttClient.connect(MQTT_HOST, MQTT_PORT);
  } else {
    connected = mqttClient.connect(MQTT_HOST, MQTT_PORT);
  }

  if (!connected) {
    Serial.printf("[MQTT] Connect failed, code=%d\n", mqttClient.connectError());
    return false;
  }

  mqttClient.onMessage(onMqttMessage);
  mqttClient.subscribe(topicCommand, 1);
  publishStatus("online");
  Serial.println("[MQTT] Connected; subscribed to cmd/model");
  return true;
}

bool publishTelemetry(const TelemetryPacket &p, bool alert) {
  StaticJsonDocument<512> doc;
  doc["schema"] = 1;
  doc["bldg"] = BUILDING_ID;
  doc["node"] = NODE_ID;
  doc["seq"] = p.seq;
  doc["ts_ms"] = p.ts_ms;
  doc["t_c"] = p.t_c;
  doc["rh"] = p.rh;
  doc["crack_mm"] = p.crack_mm;
  doc["rms_g"] = p.f.rms_g;
  doc["peak_g"] = p.f.peak_g;
  doc["crest"] = p.f.crest;
  doc["f_hz"] = p.f.f_hz;
  doc["shock"] = p.shock;
  doc["flags"] = p.flags;
  doc["edge_model"] = EDGE_MODEL_VERSION;

  if (alert) {
    doc["event"] = p.event;
    doc["score"] = p.score;
    doc["local_alarm_ms"] = p.local_alarm_ms;
    return publishJson(topicAlert, doc, 1, false);      // QoS 1, not retained
  }
  return publishJson(topicTelemetry, doc, 0, false);    // QoS 0, not retained
}

// ---------- Bounded offline buffer for ALERTS only ----------
// Newest kept, oldest dropped. Plain telemetry (QoS 0) is simply discarded
// while offline: it is stale anyway.
static const int PENDING_ALERTS_MAX = 8;
static TelemetryPacket pendingAlerts[PENDING_ALERTS_MAX];
static int pendingHead = 0;
static int pendingCount = 0;

static void pushPendingAlert(const TelemetryPacket &p) {
  if (pendingCount == PENDING_ALERTS_MAX) {
    pendingHead = (pendingHead + 1) % PENDING_ALERTS_MAX;
    pendingCount--;
    Serial.println("[COMM] Offline alert buffer full: oldest alert dropped");
  }
  pendingAlerts[(pendingHead + pendingCount) % PENDING_ALERTS_MAX] = p;
  pendingCount++;
}

// ---------- Task 1: strictly periodic acquisition ----------
void acquisitionTask(void *parameter) {
  RawWindow window;
  memset(&window, 0, sizeof(window));
  int index = 0;
  uint32_t lastStartUs = 0;
  uint32_t maxGapUs = 0;

  for (;;) {
    // One notification per hardware timer tick (100 Hz / every 10 ms).
    ulTaskNotifyTake(pdFALSE, portMAX_DELAY);
    uint32_t sampleStart = micros();
    if (lastStartUs != 0) {
      uint32_t gap = sampleStart - lastStartUs;
      if (gap > maxGapUs) maxGapUs = gap;
    }
    lastStartUs = sampleStart;

    uint8_t flags = 0;
    float ax = 0.0f;
    bool ok = readAccelerationX(ax, flags);
    float crack = readCrackMm(flags);

    // Demo control: inject one synthetic impulse into the next sample.
    if (forceShock) {
      ax += 0.12f;
      forceShock = false;
    }

    if (index == 0) {
      window.firstSampleUs = sampleStart;
      window.flags = 0;
      window.mpuReady = true;
    }

    window.ax[index] = ax;
    window.crack[index] = crack;
    window.flags |= flags;
    if (!ok) window.mpuReady = false;
    index++;

    uint32_t duration = micros() - sampleStart;
    lastAcquisitionDurationUs = duration;
    if (duration > maxAcquisitionDurationUs) maxAcquisitionDurationUs = duration;
    if (duration >= SAMPLE_INTERVAL_US) acquisitionOverruns++;

    if (index >= WINDOW_SAMPLES) {
      window.lastSampleUs = micros();
      window.maxGapUs = maxGapUs;
      window.ticksAtEnd = timerTicks;
      window.elapsedUsAtEnd = window.lastSampleUs - timerStartUs;
      maxGapUs = 0;
      // Queue length 2 absorbs short processing jitter. Never wait in acquisition.
      // If full, drop the OLDEST window and keep the newest one (fresh data wins).
      if (xQueueSend(rawWindowQueue, &window, 0) != pdTRUE) {
        if (xQueueReceive(rawWindowQueue, &droppedWindow, 0) == pdTRUE) {
          droppedRawWindows++;
        }
        if (xQueueSend(rawWindowQueue, &window, 0) != pdTRUE) {
          Serial.println("[ACQ] Window dropped after queue recovery failure");
        } else {
          Serial.println("[ACQ] Window queue full: oldest window dropped");
        }
      }
      index = 0;
    }
  }
}

// ---------- Task 2: preprocessing, features, alarm ----------
void processingTask(void *parameter) {
  RawWindow window;
  float previousCrack = -1.0f;
  uint32_t processedWindows = 0;

  for (;;) {
    if (xQueueReceive(rawWindowQueue, &window, portMAX_DELAY) != pdTRUE) continue;
    uint32_t taskStart = micros();

    // Use mean-removed data in computeFeatures; no smoothing before features.
    FeatureSet features = computeFeatures(window.ax, WINDOW_SAMPLES, SAMPLE_RATE_HZ);

    // Latest DHT22 values come from the DHT task (core 0); no sensor read here.
    float temperature, humidity;
    uint8_t flags = window.flags;
    readEnvironment(temperature, humidity, flags);

    float crackMean = 0.0f;
    for (int i = 0; i < WINDOW_SAMPLES; ++i) crackMean += window.crack[i];
    crackMean /= WINDOW_SAMPLES;

    double shockThreshold;
    double crackThreshold;
    if (xSemaphoreTake(configMutex, pdMS_TO_TICKS(20)) == pdTRUE) {
      shockThreshold = g_shockThreshold;
      crackThreshold = g_crackJumpThreshold;
      xSemaphoreGive(configMutex);
    } else {
      shockThreshold = SHOCK_PEAK_THRESHOLD_G;
      crackThreshold = CRACK_JUMP_THRESHOLD_MM;
    }

    float oldCrack = previousCrack;   // keep the OLD value before overwriting
    bool shock = features.peak_g >= shockThreshold;
    bool crackJump = (oldCrack >= 0.0f) &&
                     (fabsf(crackMean - oldCrack) >= crackThreshold);
    previousCrack = crackMean;

    bool sensorFault = (flags & (FLAG_DHT_ERROR | FLAG_MPU_ERROR | FLAG_CRACK_RANGE)) != 0;

    if (shock) {
      Serial.printf("[ALERT] SHOCK: peak=%.4f g, threshold=%.4f g\n",
                    features.peak_g, shockThreshold);
    }
    if (crackJump) {
      Serial.printf("[ALERT] CRACK JUMP: prev=%.3f mm, now=%.3f mm\n",
                    oldCrack, crackMean);
    }
    if (sensorFault) {
      Serial.printf("[ALERT] SENSOR FAULT: flags=0x%02X\n", flags);
    }

    uint32_t alarmLatencyUs = 0;
    if (shock || crackJump) {
      // YAS-6: measure detection -> buzzer, not just the tone() call.
      uint32_t detectedAtUs = micros();
      activateBuzzer();
      alarmLatencyUs = micros() - detectedAtUs;
      Serial.printf("[ALARM] detection->buzzer = %lu us\n",
                    (unsigned long)alarmLatencyUs);
    }

    TelemetryPacket packet;
    memset(&packet, 0, sizeof(packet));
    packet.seq = ++sequenceNumber;
    packet.ts_ms = makeTimestampMs(flags);
    packet.t_c = temperature;
    packet.rh = humidity;
    packet.crack_mm = crackMean;
    packet.f = features;
    packet.shock = shock ? 1 : 0;
    packet.flags = flags;
    packet.score = shock ? 1.0f : (crackJump ? 0.8f : (sensorFault ? 0.5f : 0.0f));
    packet.local_alarm_ms = alarmLatencyUs / 1000UL;

    if (shock) {
      strncpy(packet.event, "shock", sizeof(packet.event) - 1);
    } else if (crackJump) {
      strncpy(packet.event, "crack_jump", sizeof(packet.event) - 1);
    } else if (sensorFault) {
      strncpy(packet.event, "sensor_fault", sizeof(packet.event) - 1);
    }

    // Send every window to communication task; it decides telemetry cadence.
    if (xQueueSend(telemetryQueue, &packet, pdMS_TO_TICKS(10)) != pdTRUE) {
      Serial.println("[PROC] Telemetry queue full: packet dropped");
    }

    uint32_t elapsed = micros() - taskStart;
    Serial.printf("[CHRONO] PROC start=%lu us duration=%lu us seq=%lu\n",
                  (unsigned long)taskStart, (unsigned long)elapsed,
                  (unsigned long)packet.seq);
    processedWindows++;

    // Timing proof for the 100 Hz timer (printed here so acquisition never waits on Serial).
    uint32_t expectedTicks = window.elapsedUsAtEnd / SAMPLE_INTERVAL_US;
    long lostTicks = (long)expectedTicks - (long)window.ticksAtEnd;
    Serial.printf("[CHRONO] ACQ seq=%lu max_gap_us=%lu ticks=%lu expected=%lu lost=%ld max_sample_us=%lu overruns=%lu dropped=%lu\n",
                  (unsigned long)packet.seq, (unsigned long)window.maxGapUs,
                  (unsigned long)window.ticksAtEnd, (unsigned long)expectedTicks,
                  lostTicks, (unsigned long)maxAcquisitionDurationUs,
                  (unsigned long)acquisitionOverruns,
                  (unsigned long)droppedRawWindows);
  }
}

// ---------- Task 3: communication, MQTT, reconnect ----------
void communicationTask(void *parameter) {
  TelemetryPacket packet;
  uint32_t retryDelayMs = 1000;
  uint32_t lastRetryMs = 0;
  const bool brokerConfigured = mqttHostConfigured();

  if (!brokerConfigured) {
    Serial.println("[MQTT] MQTT_HOST not set in config.h -> local-only mode, no MQTT attempts");
  }

  for (;;) {
    // 1) Drain the queue FIRST so the processing task never sees it full.
    while (xQueueReceive(telemetryQueue, &packet, 0) == pdTRUE) {
      if (packet.event[0] != '\0') {
        pushPendingAlert(packet);                        // sent below, QoS 1
      } else if (mqttClient.connected() &&
                 (packet.seq % TELEMETRY_EVERY_N_WINDOWS) == 0) {
        publishTelemetry(packet, false);                 // every 4 windows, QoS 0
      }
      Serial.printf("[CHRONO] COMM seq=%lu mqtt=%d\n",
                    (unsigned long)packet.seq, mqttClient.connected());
    }

    // 2) Network housekeeping (Wi-Fi is non-blocking).
    serviceWiFi();

    if (brokerConfigured && WiFi.status() == WL_CONNECTED && !mqttClient.connected()) {
      if (millis() - lastRetryMs >= retryDelayMs) {
        lastRetryMs = millis();
        if (connectMqtt()) {
          retryDelayMs = 1000;
        } else {
          retryDelayMs = min(retryDelayMs * 2UL, 30000UL);
        }
      }
    }

    // 3) When connected: keep-alive + flush buffered alerts (one per loop).
    if (mqttClient.connected()) {
      mqttClient.poll();
      if (pendingCount > 0) {
        const TelemetryPacket &a = pendingAlerts[pendingHead];
        if (publishTelemetry(a, true)) {
          Serial.printf("[COMM] Alert published: seq=%lu event=%s\n",
                        (unsigned long)a.seq, a.event);
          pendingHead = (pendingHead + 1) % PENDING_ALERTS_MAX;
          pendingCount--;
        }
      }
    }

    serviceBuzzer();
    vTaskDelay(pdMS_TO_TICKS(20));
  }
}

// ---------- Serial demo controls ----------
void handleSerialDemoCommands() {
  if (!Serial.available()) return;
  String command = Serial.readStringUntil('\n');
  command.trim();
  command.toLowerCase();

  if (command == "shock") {
    forceShock = true;
    Serial.println("[DEMO] Shock injected into next acceleration sample");
  } else if (command == "fault on") {
    forceMpuFault = true;
    Serial.println("[DEMO] MPU6050 fault forced");
  } else if (command == "fault off") {
    forceMpuFault = false;
    Serial.println("[DEMO] MPU6050 fault cleared");
  } else if (command == "crack fault") {
    forceCrackFault = true;
    Serial.println("[DEMO] Crack out-of-range forced (flag bit 2)");
  } else if (command == "crack off") {
    forceCrackFault = false;
    Serial.println("[DEMO] Crack fault cleared");
  } else if (command == "help") {
    Serial.println("Commands: shock | fault on | fault off | crack fault | crack off | help");
  } else {
    Serial.println("[DEMO] Unknown command. Type help.");
  }
}

// ---------- Setup ----------
void setup() {
  Serial.begin(115200);
  delay(300);

  Serial.println("\n=== InfraSense Edge boot ===");
  Serial.printf("[CONFIG] Fs=%d Hz, N=%d, window=%.2f s, telemetry every %d windows\n",
                SAMPLE_RATE_HZ, WINDOW_SAMPLES,
                (double)WINDOW_SAMPLES / SAMPLE_RATE_HZ,
                TELEMETRY_EVERY_N_WINDOWS);

  pinMode(BUZZER_PIN, OUTPUT);
  digitalWrite(BUZZER_PIN, LOW);
  analogReadResolution(12);

  Wire.begin(MPU_SDA_PIN, MPU_SCL_PIN);
  if (mpu.begin()) {
    mpuAvailable = true;
    mpu.setAccelerometerRange(MPU6050_RANGE_2_G);
    mpu.setGyroRange(MPU6050_RANGE_250_DEG);
    mpu.setFilterBandwidth(MPU6050_BAND_21_HZ);
    Serial.println("[SENSOR] MPU6050 ready");
  } else {
    mpuAvailable = false;
    Serial.println("[SENSOR] MPU6050 not found; flag bit 1 will be set");
  }

  dht.begin();
  Serial.println("[SENSOR] DHT22 initialized");

  snprintf(topicTelemetry, sizeof(topicTelemetry), "%stelemetry", TOPIC_PREFIX);
  snprintf(topicAlert, sizeof(topicAlert), "%salert", TOPIC_PREFIX);
  snprintf(topicStatus, sizeof(topicStatus), "%sstatus", TOPIC_PREFIX);
  snprintf(topicCommand, sizeof(topicCommand), "%scmd/model", TOPIC_PREFIX);

  rawWindowQueue = xQueueCreate(2, sizeof(RawWindow));
  telemetryQueue = xQueueCreate(5, sizeof(TelemetryPacket));
  configMutex = xSemaphoreCreateMutex();

  if (!rawWindowQueue || !telemetryQueue || !configMutex) {
    Serial.println("[FATAL] FreeRTOS object creation failed");
    while (true) delay(1000);
  }

  // Create acquisition first so its task handle exists before timer ISR starts.
  xTaskCreatePinnedToCore(acquisitionTask, "Acquisition", 6144, nullptr, 4,
                          &acquisitionTaskHandle, 1);
  xTaskCreatePinnedToCore(processingTask, "Processing", 8192, nullptr, 3,
                          nullptr, 1);
  xTaskCreatePinnedToCore(communicationTask, "Communication", 8192, nullptr, 1,
                          nullptr, 0);
  xTaskCreatePinnedToCore(dhtTask, "DHT22", 4096, nullptr, 1,
                          nullptr, 0);

  // Arduino-ESP32 core 3.x hardware timer: 1 MHz tick, alarm every 10,000 us.
  sampleTimer = timerBegin(1000000);
  if (sampleTimer == nullptr) {
    Serial.println("[FATAL] Hardware timer initialization failed");
    while (true) delay(1000);
  }
  timerAttachInterrupt(sampleTimer, &onSampleTimer);
  timerStartUs = micros();
  timerAlarm(sampleTimer, SAMPLE_INTERVAL_US, true, 0);

  Serial.println("[READY] Timer started. Open Serial Monitor at 115200 baud.");
  Serial.println("[DEMO] Type help for shock/fault commands.");
}

void loop() {
  handleSerialDemoCommands();
  serviceBuzzer();
  delay(5); // Main loop is not part of the real-time acquisition path.
}