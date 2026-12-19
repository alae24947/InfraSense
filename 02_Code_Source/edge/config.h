// config.h - InfraSense Team 21 Edge node configuration.
// Contract values [C] MIRROR 02_Code_Source/contract/params.json (decision D1): change params.json first, then here.
// Tags: [C] contract, [A] assumption, [S] sourced.
#pragma once

// ---------------------------------------------------------------- build mode
// MODE_PUBLIC (default): wokwi.com public link, option A public broker, NO credentials anywhere (CdC F.2, README P19).
// MODE_LOCAL  : VS Code Wokwi + private Gateway -> our Docker Mosquitto (option D/E), credentials from secrets.h.
#if !defined(MODE_PUBLIC) && !defined(MODE_LOCAL)
#define MODE_PUBLIC 1
#endif

#define FW_VERSION "edge-0.2.0"   // 0.2.0: contract v3 telemetry (4-spectra average, OR of window flags)
#define NODE_ID "node1"
#define BLDG "building1"
#define TOPIC_PREFIX "m2i2a/equipe21/" BLDG "/"

#if defined(MODE_LOCAL)
#include "secrets.h"            // WIFI_SSID, WIFI_PASS, MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PASS (git-ignored)
#else
#define WIFI_SSID "Wokwi-GUEST"  // Wokwi virtual Wi-Fi, open network
#define WIFI_PASS ""
#define WIFI_CHANNEL 6           // Wokwi-GUEST is on channel 6: skips the scan (faster connect)
#define MQTT_HOST "broker.emqx.io"   // option A, public. Fallback (F.9): "broker.hivemq.com"
#define MQTT_PORT 1883
#endif
#define MQTT_KEEPALIVE_S 10      // Last Will reaches subscribers ~1.5 x keepalive after the node dies
#define MQTT_BUF 768

// ---------------------------------------------------------------- contract [C] (params.json schema 1, v2)
#define FEAT_FS_HZ 100.0
#define FEAT_N 256
#define FEAT_BAND_LO_HZ 1.0
#define FEAT_BAND_HI_HZ 20.0
#define FEAT_MIN_RMS_G 1e-6
#define TELEMETRY_EVERY_N_WINDOWS 4

// ---------------------------------------------------------------- pins (03_Simulation/diagram.json)
#define PIN_SDA 21               // MPU6050
#define PIN_SCL 22
#define MPU_ADDR 0x68
#define PIN_DHT 15               // DHT22
#define PIN_CRACK 34             // crack-gauge potentiometer (ADC1: works with Wi-Fi on)
#define PIN_DAMAGE 35            // damage potentiometer = SIMULATION CONTROL, not a sensor (README P13)
#define PIN_BUZZER 25
#define PIN_LED 26

// ---------------------------------------------------------------- local rules [A]
#define SHOCK_G_DEFAULT 0.05f        // [A] same rule as the dataset (gen_config SHOCK_WEAK overlaps it on purpose)
#define CRACK_JUMP_MM_DEFAULT 0.20f  // [A] crack opening jump between two 2 s readings
#define CRACK_RANGE_MM 5.0f          // [A provisional] ADC 0..4095 -> 0..5 mm (gen_config_v2 CRACK_RANGE_MM)
#define CRACK_RAIL_ADC 4             // ADC within 4 counts of 0 or 4095 = out of range (flag bit 2)
#define ALARM_HOLD_MS 3000           // buzzer + LED on time
#define ALARM_COOLDOWN_MS 5000       // no second alert of the same type inside this time

// ---------------------------------------------------------------- vibration injection (README P13) [A]
// x = mpu_x + s_sim(t),  s_sim = A*sqrt(2)*sin(phase) + n(t),  f_sim = f0*(1 + alpha/100*(T - 20))*(1 - d)
// Values from ia/dataset_generation/gen_config.py (building1). Every message carries flag bit 5.
#define SIM_ENABLED 1
#define SIM_F0_HZ 6.84f
#define SIM_ALPHA_PCT_PER_C (-0.10f)
#define SIM_T_REF_C 20.0f
#define SIM_A_RMS_G 0.004f
#define SIM_NOISE_RMS_G 0.0028f
#define SIM_D_MAX 0.15f              // damage pot full scale -> d = 0.15 (Danger starts at d = 0.06 [A])

// ---------------------------------------------------------------- FreeRTOS (README Step 3)
#define PRIO_ACQ 4
#define PRIO_PROC 3
#define PRIO_COMM 2
#define PRIO_ENV 1
#define STACK_ACQ 4096
#define STACK_PROC 6144
#define STACK_COMM 6144
#define STACK_ENV 3072
#define ENV_PERIOD_MS 2000
#define Q_WIN_LEN 2
#define Q_MSG_LEN 8
