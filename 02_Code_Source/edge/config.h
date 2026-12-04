#pragma once

// InfraSense Edge configuration.
//
// Source of truth: 02_Code_Source/contract/params.json (Sabrina's contract v2).
// If a contract value changes, change it here too and tell Sabrina; never fork
// the numbers silently. This file contains no secret: the public broker has no
// authentication and the MQTT host is a placeholder until Kaouther's handoff.

// ---------------------------------------------------------------------------
// Contract parameters (mirror of contract/params.json)
// ---------------------------------------------------------------------------
#define SAMPLE_RATE_HZ              100
#define SAMPLE_INTERVAL_US          (1000000UL / SAMPLE_RATE_HZ)
#define WINDOW_SAMPLES              256
#define TELEMETRY_EVERY_N_WINDOWS   4

// Contract fallback: only activate it if the team explicitly decides to.
#define FALLBACK_SAMPLE_RATE_HZ     50

// Feature definition v2: mean removed, Hann on the FFT input only, inclusive
// [1, 20] Hz band, parabolic interpolation on the log magnitude.
#define FFT_MIN_HZ                  1.0
#define FFT_MAX_HZ                  20.0
#define MIN_RMS_G                   0.000001

// Kept for documentation / host parity test. The firmware does not smooth the
// feature input because params.json says "smoothing_before_features": false.
#define FFT_USE_HANN                1
#define FFT_LOG_PARABOLIC           1
#define FEATURE_REL_TOLERANCE       0.001
#define FREQUENCY_ABS_TOLERANCE     0.01

// ---------------------------------------------------------------------------
// Pins (must match 03_Simulation/diagram.json)
// ---------------------------------------------------------------------------
#define MPU_SDA_PIN                 21
#define MPU_SCL_PIN                 22
#define DHT_PIN                     4
#define POT_PIN                     34
#define BUZZER_PIN                  25

// ---------------------------------------------------------------------------
// Identity
// ---------------------------------------------------------------------------
#define BUILDING_ID                 "building1"
#define NODE_ID                     "node1"
#define EDGE_MODEL_VERSION          "edge-0.1.0"

// ---------------------------------------------------------------------------
// Sensors and local alarm
// ---------------------------------------------------------------------------
// Potentiometer calibration: 0..4095 ADC counts -> 0..5 mm.
// TODO(contract): Sabrina must confirm the 0..5 mm range and direction.
#define POT_ADC_MAX                 4095.0f
#define CRACK_MAX_MM                5.0f

// A sample above this is treated as an outlier and replaced by the last valid
// value (flag bit 3). It matches the configured MPU6050 +/-2 g range.
#define MPU_OUTLIER_MAX_G           2.0f

// Any invalid DHT22 read raises flag bit 0 in the next processed window.
// This streak only slows down retries (2.5 s -> 10 s) and keeps bit 0 set
// while the sensor is persistently failing.
#define DHT_FAIL_STREAK_LIMIT       3

// YAS-6 threshold alarm v0, used until Maroua delivers model.h.
// score in the alert JSON is also a placeholder until the model exists.
#define SHOCK_PEAK_THRESHOLD_G      0.035
#define CRACK_JUMP_THRESHOLD_MM     0.15
#define BUZZER_ON_MS                500
#define BUZZER_FREQ_HZ              2000

// ---------------------------------------------------------------------------
// Wi-Fi / MQTT
// ---------------------------------------------------------------------------
// Wokwi's virtual access point. No password, no secret in the repository.
#define WIFI_SSID                   "Wokwi-GUEST"
#define WIFI_PASSWORD               ""
#define WIFI_CHANNEL                6

// TODO(Kaouther): replace with the team's public broker host after the handoff.
// While this string still contains REPLACE_WITH, the firmware stays in
// local-only mode and never attempts an MQTT connection.
#define MQTT_HOST                   "REPLACE_WITH_KAOUTHER_BROKER_HOST"
#define MQTT_PORT                   1883
#define MQTT_USERNAME               ""
#define MQTT_PASSWORD               ""

// If NTP is unavailable, ts_ms falls back to uptime and flag bit 4 is set.
#define NTP_SERVER_1                "pool.ntp.org"
#define NTP_SERVER_2                "time.nist.gov"
