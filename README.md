# InfraSense: Team 21: Jalon 2 execution README

UMBB · Master 2 I2A · Systèmes Embarqués et IoT · Dr. Djerbi · repo `alae24947/InfraSense` · Research pathway · simulation only

**Wokwi simulation (public, no login, no credentials):** [https://wokwi.com/projects/482507623176732673](https://wokwi.com/projects/482507623176732673): ESP32 Edge node, option A (`broker.emqx.io`). Also in `03_Simulation/wokwi_links.txt`.

| Date | Milestone (Cahier des charges V2) |
|---|---|
| **Sun 6 Dec 2026** | **Jalon 2: architecture Edge/Fog/Cloud + first prototype in simulation** |
| Sun 20 Dec 2026 | Jalon 3: working AI pipeline + operational MQTT |
| Sun 3 Jan 2027 23:59 (Algiers time) | Final ZIP `SEI2027_Equipe-21.zip`, one email, **no resend** |
| 10–14 Jan 2027 | Live demo on PC (10 min) + questions (5–8 min), every member speaks |

**Source of truth, in order:** (1) Cahier des charges V2 (CdC) incl. Annexe F; (2) Grille d'évaluation; (3) the professor's templates (Gantt, team/solution/comparison dossier); (4) our Team Work Guide; (5) this README. If this README disagrees with (1)–(3), (1)–(3) win.

**Labels.** In the report and in every measurement table, use **only [M] measured, [I] indicative (simulator), [E] estimated by calculation**, each with its method (CdC F.2, F.7, Annexe B).
- Results on our synthetic dataset are [M] *and* the "Limites de la simulation" box says the data are synthetic.
- Internal notes may also use [A] assumption, [S] source, [C] contract value. These are not measurement labels.
- A result not produced yet is *pending*; a test never run is *not run* (never "passed").
- **Flag bit 5** (`flags & 32`) marks synthetic vibration or test values in every message.

---

## 0. What Jalon 2 must contain

The CdC gives only the Jalon 2 title. The expected format (most likely a PDF with the architecture, the public Wokwi link, evidence and the updated Gantt) is **to be confirmed by Dr. Djerbi**. Until then we deliver what his Gantt template and grading grid attach to 6 Dec:

| Gantt task due ≤ 6 Dec | Requirement | Grid criterion (pts) |
|---|---|---|
| 2.1 Requirements and embedded constraints | E1 | 1 (2) |
| 2.2 Edge–Fog–Cloud diagram + data flows | E4 | 2a (2), 2b (2) |
| 2.3 Choice of sensors, boards, tools; Wokwi/VM/GitHub accounts | E4, E8 | 2b |
| 3.1 Acquisition of 3 sensors + preprocessing | E3 | 3b (1) |
| 3.2 FreeRTOS tasks, queue/semaphore, interrupt/timer | E2 | 3a (1) |
| 4.1 MQTT broker on VM/Docker (due 29 Nov, done 4 Dec: **late**) | E5 | 3c (1) |
| 6.1 Dataset ≥ 1,000 samples, documented | E7 | 4a (1.5) |
| Simulation reproducible, public link, README | E8 | 6 (2) |
| Gantt updated (real dates, % progress) | §6 | 6 |

**AI items at Jalon 2 (checked in the professor's 4 files, 6 Dec):**

| Item | Source | Status 6 Dec |
|---|---|---|
| Dataset ≥ 1,000 samples, source and generation documented, train/val/test without leakage | Gantt 6.1 (22/11 → 06/12); CdC §4.3 "Données" | ✅ v2: 14,784 rows (train 9,792 / val 2,496 / test 2,496), split by whole sequence in time order with a ≥ 2-day gap, generator stops if a check fails; documented in `04_Donnees/dataset_documentation/`; data tests 13/13 (re-run 6 Dec) |
| AI role for each layer, shown in the architecture | CdC §4.1 table, §3 row E4 | 🟠 in the report draft `01_Rapport/jalon2_brouillon.md` §2 (table + diagram updated 6 Dec: Edge TinyML/int8, Fog heavier inference + fusion + buffer, Cloud training + versioning + drift, each marked done or Jalon 3). Sabrina takes it into the report |
| Slot for inference in the firmware ("traitement/inférence" task) | CdC §3 row E2; Gantt 3.2 | ✅ task `proc` (priority 3, core 1): features + shock rule, timed as `infer` [I], parameters updatable by `cmd/model`. A model call will go there (Jalon 3). Firmware changed on 6 Dec (evening) only in the serial path: automatic `[STATS]` + chronogram capture at 65 s, `comm` traced while it waits for Wi-Fi (see §1). `proc` unchanged |
| Baseline + advanced model, trained on the Cloud: **in progress, not finished** | Gantt 6.2 (29/11 → 13/12); CdC §4.3 "Modélisation" | 🟠 started 6 Dec: `ia/training/train_edge_v2.py` (Edge shock + fault detectors; reference rule vs logistic regression vs random forest; validation only, test not used), results `ia/training/results_edge_v2_val.md`. Fog state model, test score and compression (6.3) still to do. Gantt 6.2 = in progress, never *done* |

The Fog temperature compensation is also fitted on dataset v2 (linear regression on the train split).

### 0.1 Simulation evidence we collect for Jalon 2 (scope decided 6 Dec)

From 6 Dec we collect **only** the evidence for the "first prototype in simulation" items below. Report, Gantt and Tableau 1/RACI stay Sabrina's part.

| Item (source) | Proof the CdC expects | What we save | Where | Status |
|---|---|---|---|---|
| **E3**: ≥ 3 sensors, preprocessing, JSON/CSV with timestamp (Gantt 3.1, ends 29/11; CdC §3 row E3) | code + data extract | serial text while moving the DHT22, the **left** potentiometer (`crack`, GPIO 34) and the MPU6050 | `03_Simulation/serial/task1_boot.txt` | ✅ 6 Dec run (8 min): T 20 → 80 → 20 °C, crack 0 → 4.44 → 2.39 mm, 3 shocks + 1 `crack_jump` alert; checker 6/6 PASS |
| | | broker log: the timestamped JSON messages (`ts_ms`) | `03_Simulation/mqtt_logs/2026-12-06_task2/sub_public.log` | ✅ 6 Dec 21:02 (Test A): `online`, 34 telemetry messages with `ts_ms`, 3 QoS 1 shock alerts, `cmd/model`, Last Will `offline`; IT-1: 55 accepted, 1 rejected (known P5: `f_hz` 0.29 Hz in a shock window) |
| **E2**: FreeRTOS, ≥ 3 tasks, queue/semaphore, interrupt/timer, periods and priorities justified (Gantt 3.2, ends 06/12; CdC §3 row E2) | code + chronogram | `[STATS]` + `[TR] begin … [TR] end`, printed **automatically at 65 s** (no typing; `s` and `c` still work), in one file | `03_Simulation/serial/task3_stats_chrono.txt` | ✅ 6 Dec 20:38 run (whole serial output): `[STATS]` at 61, 72 and 121 s, `[TR]` 492 events over 2.01 s, all 4 tasks; checker 3/3 PASS |
| | | chronogram drawn by `check_wokwi_evidence.py` | `03_Simulation/chronogram/chronogram.svg` (+ `chronogram_zoom_proc.svg`, PNG copies) | ✅ whole 2 s + zoom on the `proc` run |
| **E8**: simulation runs, public link, Edge runs the real ESP32 C/C++ code (CdC §3 row E8, §5; Annexe F.2) | public link + README | link file | `03_Simulation/wokwi_links.txt` | ✅ |
| | | one screenshot: `sketch.ino` and serial `MQTT connected` both visible | `03_Simulation/screenshots/01_boot_connected.png` | ✅ 6 Dec 18:55 |
| | | project files (`diagram.json`, `sketch.ino`, `.h`) | `03_Simulation/` | ✅ |
| **Broker in Docker** (Gantt 4.1, ends 29/11) | running broker | IT-6 broker log + tests | `03_Simulation/mqtt_logs/2026-12-06_acl/` | ✅ 6/6 (re-run 6 Dec) |
| **Dataset ≥ 1,000 samples** (Gantt 6.1, ends 06/12) | dataset + documentation | nothing from Wokwi | `04_Donnees/` | ✅ |

The left potentiometer (`crack`) is a sensor. The right one (`damage`, GPIO 35) is a simulation control, not a sensor (P13): it lowers `f_hz`.

**Final-ZIP evidence (due 3 Jan), collected early on 6 Dec evening:** `cmd/model` downlink (`task2_mqtt.txt`) ✅, shock → buzzer (`task4_shock.txt`) ✅, network cut IT-7 (`task4_it7_network_cut.txt`) ✅, IT-8 on device (`it8/serial_device.txt`) ✅ (see §1). Still missing: Wokwi PCAP. Annexe F.2 and grid 3c require them in the final ZIP. **No video (decided 6 Dec):** the professor runs the public Wokwi link himself. `check_wokwi_evidence.py` → **WOKWI EVIDENCE: COMPLETE** (27 PASS; the video is an INFO line; on the broker log, IT-1 tolerates only the known P5 rejection and names it).

---

## 1. Current status (Sun 6 Dec 2026, 22:05, branch `feat/data`, **not committed**)

All the work below exists only in the working tree of `feat/data`. **Nothing is pushed to GitHub until Alae says so** (§2b Task 10).

**Summary.** The Jalon 2 evidence of §0.1 is complete, and the Wokwi evidence of the final ZIP was collected early (Tasks 2, 4 and 5). All 9 local checks pass after the last code change. Left: Sabrina's report, Gantt and Tableau 1 (+ RACI), the contract freeze, IT-9, and the commit on Alae's order.

**Wokwi runs, 6 Dec** (public project, firmware `edge-0.1.0`, timings from the simulator clock [I]):

| Run | Evidence | Result |
|---|---|---|
| 19:15 sensors (E3) | `serial/task1_boot.txt` | T 20 → 80 → 20 °C, crack 0 → 4.44 → 2.39 mm, damage pot → `f_hz` 6.84 → 5.87 Hz, 3 shocks + 1 `crack_jump`; MQTT alerts `ok=1` in 176–232 ms; 0 missed ticks |
| 20:38 chronogram (E2) | `serial/task3_stats_chrono.txt`, `chronogram/` | 492 events over 2.01 s, all 4 tasks. acq every 10.0005 ms (sd 6 µs, 9.977–10.024 ms), 0.67 ms per run, 6.8 % of core 1; proc 25.1 ms per 2.56 s window, **preempted twice by acq** with no sampling delay; comm every 50 ms, ≈ 4 µs; env 5.4 ms every 2 s (DHT22 read). Over 72 s: timer min 4.374 / max 15.827 ms, 0 missed ticks, 0 overflow, 0 lost messages |
| 21:02 Test A (Task 2 + Task 4) + public-broker log (E3, E8) | `serial/task2_mqtt.txt`, `serial/task4_shock.txt`, `mqtt_logs/2026-12-06_task2/sub_public.log` | `cmd/model` edge-0.1.1 **applied**, edge-0.0.9 **rejected** (version not newer); 3 shocks → buzzer in 20–23 ms, alerts `ok=1` in 155–368 ms; broker log: `online`, 34 telemetry with `ts_ms`, the 3 alerts, `cmd/model`, Last Will `offline`; IT-1: 55 accepted, 1 rejected (P5: `f_hz` 0.29 Hz) |
| 21:20 Test B, IT-7 | `serial/task4_it7_network_cut.txt` | broker unreachable (`MQTT_HOST "broker.invalid"`, Wokwi copy only); 2 shocks → buzzer in 22 ms **without broker**; unsent alerts kept and retried (P29) |
| 21:35 Test C, IT-8 on device | `it8/serial_device.txt` | **44 PASS + 1 INFO, 0 FAIL** (INFO = `out_of_band_25Hz`, P6); `compute_features` 20.1 ms mean, first call 116.5 ms |

Free stack at 72 s (20:38 run; that log prints ×4, see P27): acq 2,960 / 4,096 B, proc 3,348 / 6,144 B, comm 2,520 / 6,144 B, env 2,140 / 3,072 B; heap 185 kB free. `infer max` ≈ 124 ms in `[STATS]` is the first window only (first `compute_features` call). No video (team decision): the professor runs the public link himself.

**Code changes on 6 Dec:**
- Firmware: automatic `[STATS]` + chronogram capture at 65 s (P28); `comm` traced while it waits for Wi-Fi; free stack no longer ×4 (P27). Builds `public` and `it8`: SUCCESS (20:50). `03_Simulation/` re-synced, and the Wokwi project holds the same `sketch.ino`.
- `plot_chronogram.py`: whole trace by default, zoom with `--start-ms`/`--ms`, prints each task's share and the preemptions of `proc`.
- `check_wokwi_evidence.py`: reads the 21:02 broker log (`2026-12-06_task2/`, also checks `cmd/model`); IT-1 there tolerates only the known P5 rejection and names it; video = INFO (no video, by decision).
- `run_it8_host.sh`, `run_edge_logic_host.sh`: print to stdout only; `run_all_checks.sh` keeps one log per check in `03_Simulation/checks/` (no more duplicate or intermediate files).
- AI: `ia/training/train_edge_v2.py` (task 6.2 started, validation only); `scikit-learn` 1.9.1 + `joblib` 1.6.0 pinned; model files git-ignored (regenerable).
- Report draft: AI role per layer (Fog row corrected: the crack is stored but not yet in the decision; sending the buffer to the Cloud is Jalon 3) and the FreeRTOS table with the measured values.

**Wokwi lessons for the next runs:**
- Run **one copy** of the simulation at a time, team and professor included (P26).
- Record each broker capture in a **new folder**: `tee` empties the file it writes.
- `Wokwi-GUEST` Wi-Fi was unstable on 6 Dec evening (`lastError=-3`): retry later, or use the F.9 fallback `broker.hivemq.com`.

**Clean-up for a minimal push (6 Dec):**
- Moved to a backup folder outside the repo (not pushed): the 20:53 public-broker capture `mqtt_logs/2026-12-05_optionA/` (6 messages, wrong date in its name; the 21:02 capture holds all it had, plus alerts and `cmd/model`), the broker and end-to-end logs of 4–5 Dec (re-run on 6 Dec), the IT-8 desktop intermediate files and the old double-precision run, the duplicate `checks/edge_logic_host.log`, the `.gitkeep` of `01_Rapport/` and `03_Simulation/mqtt_logs/`.
- Git-ignored, kept on the PC: the professor's 4 files at the root, `desktop.ini`, `00_Equipe/ai_usage_declaration.md`, `00_Equipe/ai_usage_log.md`.
- Deleted: 3 failed public-broker captures of 6 Dec.

**Who does what for Jalon 2 (decided 5 Dec):**
- **Alae (this README):** code, tests and the Wokwi evidence (R3–R11, §0.1 and §2b Task 10).
- **Sabrina:** the report (R1, R2, R15, E1, energy), the Gantt (R12), Tableau 1 + RACI (R13) and the contract freeze. Not tracked in detail here.
- **AI-usage declaration (R14): not done** by the team.
- `00_Equipe/team_sheet.docx` and `contributions.docx` stay as committed; the `ai_usage_*.md` files are git-ignored.

Environment: Windows 11, Python 3.13.16 + pinned `02_Code_Source/requirements.txt` in `.venv`, Docker 29.10.1 (Mosquitto 2 and `gcc:14` images), PlatformIO 6.2.0 in `.venv`.
One command re-runs every local check: `bash 02_Code_Source/scripts/run_all_checks.sh --broker` → **9/9 PASS** [M] (last run 2026-12-06T20:37Z; Docker Desktop must be running and the broker started: `cd 02_Code_Source && docker compose up -d mosquitto`). ESP32 build `public` + `it8`: SUCCESS (6 Dec, after the last firmware change).

**Pre-submission check (6 Dec, 22:00) [M]:** the files a commit would hold (`git ls-files -co --exclude-standard`: **144 files, 3.4 MB**, largest `dataset_v1.csv` 2.1 MB) were copied to an empty folder. There, `generate_v2.py` rebuilt `dataset_v2.csv` byte-identical (md5 `e45820de…`), then `run_all_checks.sh` → **7/7 PASS** and `check_wokwi_evidence.py` → **COMPLETE**. None of the 3 real broker passwords of `.env` appears in those files; no `.exe`, `.env`, `passwd`, `secrets.h`, `*.sqlite`, `ai_usage_*`, build output or professor's file. The two `00_Equipe/*.docx` are the unchanged committed copies. On the first try one `docker run` of IT-8 hung (Docker Desktop); the re-run took 9 s.

### 1.0 Progress towards Jalon 2 (estimate)

Score per deliverable (§2): 1 = done and tested, 0 = not started, in between = share of the work done (judgement, not a measurement).

| Group | Deliverables | Score | Progress |
|---|---|---|---|
| Code and technical evidence (ours) | R3 0.9 · R4 1 · R5 0.95 · R6 1 · R7 1 · R8 1 · R9 0.9 · R10 0.95 · R11 0.85 | 8.55 / 9 | **≈ 95 %** |

- Below 1: R3 private-window check not run; R5 DHT22 error case not shown in Wokwi; R9 no Wokwi PCAP (no video, by decision); R10 schema to commit (P10); R11 IT-9 not run.
- Sabrina's documents (R1, R2, R12, R13, R15) and R14 (not done) are not scored here.
- Not counted: the commit/push (only on Alae's order) and sending the PDF (§2b Task 10).

### 1.1 Code: what exists and how it was checked

| Layer | Component | Files | Status | Test that proves it |
|---|---|---|---|---|
| Data | Datasets v1 (13,824 rows) and v2 (14,784 rows), generator, leakage-free split | `02_Code_Source/ia/`, `04_Donnees/` | ✅ [M] | `run_data_tests.py` → **13/13 PASS** (needs `dataset_v2_schema.json`, to commit: P10) |
| Contract | `params.json` v2 [C] + 6 JSON schemas (telemetry, alert, status, cmd/model, fog/state, common) + 6 examples | `02_Code_Source/contract/` | ✅ written, 🟠 **proposal** (Sabrina approves, Step 2) | `validate_contract.py` → **28/28 PASS** (IT-1) |
| Edge | Feature extraction in C++ (Hann + FFT 256 + log-parabola, band 1–20 Hz) | `edge/features_edge.h` | ✅ [M] | `run_it8_host.sh 0` and `1` → **44 PASS + 1 INFO, 0 FAIL** (float), 45/45 (double): IT-8 desktop half |
| Edge | Hardware-free logic: vibration injection (P13), flags 0–6, shock + crack-jump rules, JSON builders, strict `cmd/model` parser | `edge/edge_logic.h` | ✅ [M] | `run_edge_logic_host.sh` → **33 PASS**; the 10 messages it builds pass IT-1 `--strict` |
| Edge | FreeRTOS firmware: 100 Hz timer ISR, tasks acq/proc/comm/env, queues `qWin`/`qMsg`, `envMutex`, software timer, raw-I2C MPU6050, DHT22, 2 pots, buzzer + LED, NTP, MQTT (QoS 0/1, LWT, backoff, `cmd/model`), serial commands `t`/`s`/`c`, IT-8 replay build | `edge/firmware.ino`, `edge/config.h` | ✅ **compiles** [M]; ✅ runs in Wokwi | `pio run -e public` and `-e it8` → SUCCESS (RAM 19.9 %, Flash 81.0 % / 84.6 %, Arduino core 4.0.0). Wokwi 6 Dec: sensors, MQTT both ways, LWT, shock, IT-7, IT-8 on device, chronogram (§1) |
| Edge | Wokwi circuit + wokwi.com copy | `edge/diagram.json`, `03_Simulation/{sketch.ino, config.h, features_edge.h, edge_logic.h, diagram.json, libraries.txt}` | ✅ in sync | `sync_wokwi.sh --check` → PASS |
| Fog | Mosquitto 2 in Docker, passwords (`edge21`, `fog21`, `viewer21`) + least-privilege ACL | `docker-compose.yml`, `fog/mqtt/config/`, `scripts/make_env.sh` | ✅ [M] | `test_broker_acl.sh` → **IT-6 6/6 PASS**, evidence `03_Simulation/mqtt_logs/2026-12-06_acl/` |
| Fog | Fog service: contract validation, temperature compensation fitted on v2 train (`f_exp = 6.9755 − 0.007465·T`), median of K = 12 windows, state 0/1/2, SQLite, `fog/state` retained | `fog/anomaly_detection/`, `fog/temperature_compensation/`, `fog/storage/`, `fog/service/` | ✅ [M] (bonus item) | `test_fog_engine.py` → **10/10**; `test_e2e_local.sh` → **7/7** (emulated Edge → broker → Fog → viewer, Normal → Surveillance → Danger), evidence `03_Simulation/mqtt_logs/2026-12-06_e2e_local/` |
| AI | Task 6.2 (in progress): Edge shock and sensor-fault detectors, reference rule vs logistic regression vs random forest on the 4 Edge features | `ia/training/train_edge_v2.py`, `ia/training/results_edge_v2_val.md` | 🟠 started 6 Dec [M] | validation split only (test kept for one final score): shock F1 0.78 (rule) / 0.94 / 0.98; fault F1 0.57 / 0.59 |
| Cloud | FastAPI, database, dashboard | `cloud/*/README.md` | ⏳ Planned (Jalon 3) | — |
| Docs | READMEs for every code folder, `08_Startup`, `09_Materiel_reel` | `**/README.md` | ✅ written | IT-9 (outsider follows it): *not run* |
| Report | Draft of R1 (Mermaid architecture), R2 (placement table), R15 (limits box), E1, energy method: input for Sabrina | `01_Rapport/jalon2_brouillon.md` | 🟠 AI-assisted draft (Sabrina's report) | — |

---

## 2. Jalon 2 deliverable checklist (scope: Jalon 2 only)

**Done** = file/evidence exists in the working tree · **Test** = ✅ PASS · ❌ FAIL · ⬜ not run · — no test applies. No test has failed so far.

| # | Deliverable | Done? | Test and result | What is missing | §2b task |
|---|---|---|---|---|---|
| R1 | Architecture figure: 3 layers, flows, MQTT topics/QoS, REST, AI per layer, model-update path, storage | 🟠 draft | — | Sabrina | — |
| R2 | Placement justification + rejected alternatives | 🟠 draft | — | Sabrina | — |
| R3 | Public Wokwi link, full circuit, no password | ✅ public: https://wokwi.com/projects/482507623176732673 | ⬜ "opens without login in a private window" | Open it in a private window; check `sketch.ino` there has no password | 1 |
| R4 | FreeRTOS: ≥ 3 tasks, queue/mutex, hw timer, priorities justified, chronogram, no blocking | ✅ (4 tasks, 2 queues, mutex, sw timer, 100 Hz ISR) | ✅ logic host test 33/33 · ✅ ESP32 build · ✅ chronogram (Wokwi, 6 Dec) · ✅ 60 s jitter [I] | Table in the report (draft §4) | 3 |
| R5 | 3 sensors, preprocessing, sensor-error flags, timestamped JSON | ✅ | ✅ host test (flags, null rules, 10 messages pass IT-1 `--strict`) · ✅ Wokwi sensor checks (DHT22, crack pot, MPU6050, damage pot; `task1_boot.txt`) · ⬜ DHT22 error case in Wokwi | Optional: DHT22 error case | 1 |
| R6 | Real MQTT Edge → broker: topics, QoS 0/1, LWT, `cmd/model` | ✅ | ✅ connect `status_ok=1 sub_ok=1` · ✅ telemetry + status on the public broker · ✅ QoS 1 alert `ok=1` · ✅ LWT `offline` · ✅ `[CMD] applied` / `rejected: version not newer` · ✅ IT-1 on the captures (1 rejected in Test A = P5) | — | 2 |
| R7 | Broker in Docker, passwords + ACL | ✅ | ✅ IT-6 6/6 (re-run 6 Dec) | — | — |
| R8 | Local alarm on shock, detection→buzzer time [I] | ✅ | ✅ shock rule host test · ✅ accelX shock in Wokwi (buzzer 20–23 ms) · ✅ IT-7 (network cut, buzzer 22 ms) | — | 4 |
| R9 | Evidence: serial, broker logs, compose logs, video | ✅ | ✅ `serial/`, `mqtt_logs/`, `checks/`, `chronogram/`, `it8/`, screenshot | No video (decision); Wokwi PCAP not taken | 1–5 |
| R10 | Dataset ≥ 1,000 samples, documented, leakage-free split | ✅ | ✅ data tests 13/13 | Commit `04_Donnees/dataset_v2_schema.json` (P10) or a fresh clone gets 5/13 | 10 |
| R11 | README an outsider can follow | ✅ | ⬜ IT-9 | A member who wrote no code follows §4 on another PC | 10 |
| R12 | Gantt | — | — | Sabrina | — |
| R13 | Tableau 1 + RACI | — | — | Sabrina (files stay local, not pushed) | — |
| R14 | AI-usage declaration | **not done** (team decision) | — | — | — |
| R15 | "Limites de la simulation" box | 🟠 draft (README §5) | — | Sabrina | — |
| E1 | Requirements and embedded constraints table | 🟠 draft | ✅ RAM 19.9 % / Flash 81.0 % measured · ✅ inference time [I]: `compute_features` 20.1 ms mean (IT-8 on device) | Sabrina puts the values in the table | 5 |
| — | Contract freeze (schemas + v3 decisions) | 🟠 proposal | ✅ IT-1 self-test 28/28 | Sabrina's approval | 9 |
| — | Commit/push, final PDF sent to Dr. Djerbi | 🔴 | — | Push **only when Alae says so**; PDF by Sabrina | 10 |

### 2.1 Tests: run vs not run

| Test | Covers | Result |
|---|---|---|
| Data tests (13) | R10 | ✅ 13/13 |
| IT-1 contract self-test | contract, R5 | ✅ 28/28 |
| IT-1 on a real Wokwi capture | R5, R6 | ✅ `2026-12-06_task2`: 55 accepted, 1 rejected (P5: `f_hz` 0.29 Hz in a shock window; `check_wokwi_evidence.py` names it) |
| IT-5 Wokwi Edge → public broker (telemetry, QoS 1 alert, LWT, `cmd/model`) | R6 | ✅ all four (Test A, 6 Dec) |
| IT-6 broker refuses anonymous / wrong password / forbidden topics | R7 | ✅ 6/6 |
| IT-7 local alarm fires with the network cut | R8 | ✅ Wokwi 6 Dec (Test B) |
| IT-8 desktop: C++ = Python features on 45 vectors (float, clamp off / on) | E1, R5 | ✅ 44 PASS + 1 INFO, 0 FAIL |
| IT-8 on device | E1, R5 | ✅ 44 PASS + 1 INFO, 0 FAIL (Wokwi 6 Dec, Test C) |
| IT-9 a member who wrote none of the code follows this README | R11 | ⬜ not run |
| Edge logic host test | R4, R5, R8, `cmd/model` | ✅ 33/33 |
| ESP32 build `public` + `it8` | R4 | ✅ SUCCESS |
| Fog engine unit test | bonus | ✅ 10/10 |
| End-to-end local (emulated Edge → broker → Fog) | R6 method, bonus | ✅ 7/7 |
| Wokwi files in sync | R3 | ✅ |
| Public link without login | R3 | ⬜ not run |
| Sensor checks in Wokwi (sliders, pots, DHT error, damage → `f_hz`) | R5 | ✅ sliders, pots, damage → `f_hz` (6 Dec) · ⬜ DHT error case |
| Chronogram + 60 s jitter | R4 | ✅ Wokwi 6 Dec 20:38 [I]: acq period 10.0005 ms (sd 6 µs, 9.977–10.024 ms), 0 missed ticks; proc preempted twice by acq |
| Shock → buzzer in Wokwi | R8 | ✅ 20–23 ms [I] (6 Dec) |
| Fresh copy (committable files only), 7 offline checks | R10, R11 | ✅ 6 Dec 22:00: 144 files, 3.4 MB; `dataset_v2.csv` regenerated byte-identical; 7/7 PASS; Wokwi evidence COMPLETE |
| No real password / no `.exe` / ZIP ≤ 20 MB | F.2, CdC 7.1 | ✅ 6 Dec 22:00: no real password value (only the placeholders of `.env.example` / `secrets.h.example`); no `.exe`, `.env`, `passwd`, `secrets.h`, `*.sqlite`; 3.4 MB ≤ 20 MB |

**Bonus (only after R1–R15):** Fog service consuming MQTT; Cloud FastAPI + SQLite; first Grafana/Node-RED panel; first Edge model exported to C.

---

## 2b. What is left for Jalon 2, in order, and how to test each part

Deadline **Sun 6 Dec 2026**. **Status 6 Dec, 22:05: Tasks 1–5 done** (results in §1); left: Tasks 7–10. The steps below stay as the method to reproduce each capture. Write every result into §1–§2 and the report with its label ([M]/[I]/[E]). A test that was not run stays *not run*.

Save each capture under the **exact name** below, then run `python 02_Code_Source/scripts/check_wokwi_evidence.py`: it prints MISSING/PASS/FAIL per file, runs IT-1 on the broker log, draws the chronogram and checks IT-8. Done when it prints `WOKWI EVIDENCE: COMPLETE`.

| Task | File |
|---|---|
| 1 | `03_Simulation/serial/task1_boot.txt` (+ a screenshot) |
| 2 | `03_Simulation/serial/task2_mqtt.txt` + `03_Simulation/mqtt_logs/2026-12-06_task2/sub_public.log` (the public-broker capture, also used for Tasks 1 and 4; to check a new capture, change `PUB` in `check_wokwi_evidence.py`) |
| 3 | `03_Simulation/serial/task3_stats_chrono.txt` (the `[STATS]` lines and the `[TR]` capture in one file) |
| 4 | `03_Simulation/serial/task4_shock.txt`, `03_Simulation/serial/task4_it7_network_cut.txt` (no video: team decision) |
| 5 | `03_Simulation/it8/serial_device.txt` |

Serial text: click in the Wokwi serial monitor, Ctrl+A (or drag from the first to the last line), Ctrl+C, paste into the `.txt` file in VS Code, save as UTF-8. Text above the boot line (`ets Jul 29 2019`) comes from the circuit labels: delete it.

### Task 1: Wokwi run and public link (R3, R5) · 45 min · BLOCKING
1. Open the public project (link at the top). If it must be rebuilt: wokwi.com → New project → ESP32 (Arduino); replace `sketch.ino`, `diagram.json` and `libraries.txt` with the files in `03_Simulation/` (`libraries.txt` = 2 lines: `MQTT`, `DHT sensor library for ESPx`); add `config.h`, `features_edge.h`, `edge_logic.h` with the "+" (new file) button, same names.
2. Press ▶. If it does not compile, copy the full error and fix it in `02_Code_Source/edge/` (never in `03_Simulation/` directly), then `bash 02_Code_Source/scripts/sync_wokwi.sh` and re-upload.
3. Check the project is **Public** and opens in a private window without login (Annexe D).

| Check (serial monitor) | Pass when |
|---|---|
| Boot | `InfraSense edge-0.1.0 … mode=PUBLIC sim=1`, `MPU6050 OK`, `tasks started: acq(4,c1) proc(3,c1) comm(2,c0) env(1,c0), timer 100 Hz …` |
| Network | `WiFi OK ip=…` then `MQTT connected host=broker.emqx.io … status_ok=1 sub_ok=1` within ≈ 30 s |
| Telemetry | a `[TEL]` line every ≈ 10 s with `f_hz` ≈ 6.84 at T = 20 °C, `flags` has bit 5 (32) |
| R5 sensors | DHT22 slider changes `T=`; crack pot changes `crack=`; set DHT22 to an error/edge value or disconnect it in `diagram.json` → `t_c`/`rh` null and flag bit 1 |
| Damage model (P13) | damage pot up → `d=` rises and `f_hz` falls (≈ 6.84·(1−d)); DHT22 at 40 °C → `f_hz` ≈ 6.70 |
| Public link | opens without login; `sketch.ino` contains **no password** (MODE_PUBLIC) |

Failure: stuck before `MQTT connected` → set `MQTT_HOST` in `config.h` to `broker.hivemq.com` (F.9) and use that host in all commands.

### Task 2: MQTT on the real network (R6, IT-5, IT-1) · 30 min
Follow §4 Step 1a. Save the serial text as `03_Simulation/serial/task2_mqtt.txt`.

**PowerShell 5.1 strips the inner double quotes** of `-m '{"schema":…}'` when calling `docker`, so the Edge prints `[CMD] rejected: malformed JSON`. In PowerShell escape them: `-m '{\"schema\":1,\"version\":\"edge-0.1.1\",\"params\":{}}'`; in Git Bash the command works as written.

Optional (bonus, P21): run the Fog service read-only on the public broker during the same session: `python 02_Code_Source/fog/service/fog_service.py --host broker.emqx.io --read-only` and keep its log.

### Task 3: FreeRTOS evidence (R4) · 20 min
1. Let the simulation run **≥ 70 s**, no typing needed: at 65 s the firmware prints the `[STATS]` line by itself (timer jitter n/mean/min/max (µs), `missed_ticks`, `overflow`, `msg_dropped`, free stack per task, heap: the 60 s jitter log [I]), then captures 2 s of task activity. Typing `s` and `c` still works where Wokwi's serial input does (it did not on 6 Dec). Works without Wi-Fi.
2. Copy everything from `[STATS] uptime=65s` to `[TR] end`. Put it in `03_Simulation/serial/task3_stats_chrono.txt`.
3. `check_wokwi_evidence.py` draws `03_Simulation/chronogram/chronogram.svg`, the whole trace (or by hand: `python 02_Code_Source/scripts/plot_chronogram.py 03_Simulation/serial/task3_stats_chrono.txt -o 03_Simulation/chronogram/chronogram.svg`). Zoom on the `proc` run: add `--start-ms 530 --ms 40 -o 03_Simulation/chronogram/chronogram_zoom_proc.svg` (pick the window from the trace). PNG copies for the report: render the SVG in a browser (6 Dec: headless Edge `--screenshot`).

| Pass when |
|---|
| `missed_ticks=0`, `overflow=0`; acq period ≈ 10 000 µs in the plot summary; jitter max reported with [I] |
| SVG shows acq every 10 ms on core 1, proc after each 256-sample window, comm and env on core 0 not delaying acq (P15) |
| Every task's free stack > 0 (no overflow); put the numbers in the report's R4 table with the priority justification from `edge/README.md` |

### Task 4: local alarm and IT-7 (R8) · 20 min
1. Normal network: move the MPU6050 **accelX** slider sharply. Pass: `[SHOCK] … peak_g=… >= 0.050 buzzer latency=… us [I]`, buzzer and red LED on ≈ 3 s, then `[ALERT q1] … ok=1`. Save as `task4_shock.txt`.
2. **IT-7, network cut:** in the wokwi.com copy of `config.h` set `MQTT_HOST` to `"broker.invalid"` (do not change the repo file, do not save; keep the next line `#define MQTT_PORT 1883`), ▶, wait for `MQTT connect failed …`, then move accelX. Pass: `[SHOCK]` + buzzer/LED **still** fire while MQTT is down. Save as `task4_it7_network_cut.txt`. Restore `broker.emqx.io` after: the professor uses this project.

### Task 5: IT-8 on the device · 15 min
1. In a **second** wokwi.com project (copy of Task 1), add the file `it8_vectors.h` from `02_Code_Source/edge/` (128 KB) and put `#define IT8_REPLAY 1` as the very first line of `sketch.ino`.
2. ▶, wait for `IT8 end`, copy the serial into `03_Simulation/it8/serial_device.txt`.
3. `python 02_Code_Source/scripts/it8_serial_check.py 03_Simulation/it8/serial_device.txt`

Pass: exit 0, 0 FAIL per vector file (1 INFO for `out_of_band_25Hz` is expected, P6). The `us` values give `compute_features` time per window [I] for E1. (Same test with PlatformIO: `pio run -e it8` + VS Code Wokwi.)

After any firmware change, re-run the ESP32 build (last: 6 Dec, SUCCESS): `cd 02_Code_Source/edge && ../../.venv/Scripts/python -m platformio run -e public` (first run downloads ≈ 200 MB of toolchain), and put RAM/Flash in E1.

### Tasks 7 and 8: report, Gantt, Tableau 1 + RACI · Sabrina
Not in our scope. What we hand her: the Task 1–5 results with their labels ([I] for Wokwi timings), RAM/Flash, the `[STATS]` numbers and the chronogram SVG, and the draft `01_Rapport/jalon2_brouillon.md`. The AI-usage declaration (R14) is not done.

### Task 9: contract freeze · Sabrina, 30 min
§4 Step 2.

### Task 10: IT-9, then commit and push **only when Alae says so**
1. **IT-9:** a member who wrote none of the code follows §4 Step 0 and Step 1b on another PC (copy of the folder, or a clone once pushed). Pass: same results; write their note in `03_Simulation/checks/it9.md`.
2. Before any push: `bash 02_Code_Source/scripts/run_all_checks.sh --broker` → 9/9 PASS, and `git grep -n -i "password\|passwd"` shows no real password.
3. On Alae's order only: commit. Include `04_Donnees/dataset_v2_schema.json` (P10), `03_Simulation/` evidence, `08_Startup/README.md`, `09_Materiel_reel/README.md`. Since 6 Dec `.gitignore` keeps out everything that must not be pushed (the professor's files, `desktop.ini`, `ai_usage_*.md`, secrets, builds, regenerable CSVs, models, `*.sqlite`): check `git status --short` before committing. **Never** commit a filled `00_Equipe/team_sheet.docx` or `contributions.docx`.
4. Sabrina compiles the PDF and sends it to Dr. Djerbi.

### Definition of done for Jalon 2

| Grid item | Done when | Status 6 Dec |
|---|---|---|
| 1 (E1) | constraint table with measured RAM/Flash and inference time [I] | values ready (§1, §2 E1); table: Sabrina |
| 2a, 2b (E4) | final architecture figure + placement table in the PDF | draft ready (`01_Rapport/jalon2_brouillon.md` §2–3); PDF: Sabrina |
| 3a (E2) | chronogram SVG + `[STATS]` jitter line, priorities justified | ✅ evidence; FreeRTOS table in draft §4 |
| 3b (E3) | Task 1 sensor checks + flags shown in serial/IT-1 | ✅ |
| 3c (E5) | IT-6 + IT-5 (QoS 1 `ok=1`, LWT) | ✅ both |
| 4a (E7) | data tests 13/13 on a fresh clone (after P10 commit) | ✅ on a fresh copy (§2.1); commit pending |
| 6 (E8, §6) | public link opens without login, IT-9 passed; Gantt PDF (Sabrina) | link ✅; private-window check and IT-9 ⬜; Gantt: Sabrina |

---

## 3. Problems found and their fixes

Numbers are referenced from code comments: keep them stable. "J2" = must be handled for Jalon 2.

### 3.1 Repository
| # | Problem | Fix | J2 |
|---|---|---|---|
| P2 | `.gitignore` ignored `*ai_usage_log*`, but the CdC requires the declaration in `00_Equipe` | Team decision 5 Dec: no AI declaration. Since 6 Dec `.gitignore` keeps `00_Equipe/ai_usage_declaration.md` and `ai_usage_log.md` local | done |
| P3 | No JSON schemas or example messages | Added `contract/schemas/`, `contract/examples/`, `scripts/validate_contract.py` (Sabrina approves) | done |
| P4 | `clean_sine_6.84Hz` exists in **both** vector files with different windows → name-keyed IT-8 results collide → **false FAIL** [M] | `run_it8_host.sh` checks per file. Jalon 3: prefix extra names in `make_test_vectors_extra.py` | done |
| P5 | `f_hz` exceeds the 1–20 Hz band: v1 2 rows (spike faults, max 20.67 Hz); v2 2 rows, **one on a clean window** (20.07 Hz) [M]. Cause: unclamped log-parabola at band-edge bin 51. Also seen in Wokwi on 6 Dec at the **low** edge, in shock windows: 0.29 Hz (rejected by IT-1 in the Test A log) and −0.72 Hz [I] | Contract v3 proposal: clamp delta to [−0.5, 0.5]. `features_edge.h` has `FEAT_CLAMP_DELTA`; all 45 vectors still pass with it on [M]. Also check that the shock-window values are clamped too | proposal |
| P6 | Out-of-band energy gives an arbitrary `f_hz` (vector `out_of_band_25Hz`: Python 14.87 Hz vs C++ 14.33 Hz) | Informational vector. Jalon 3: peak-validity rule → `f_hz = 0` + flag | NO |
| P7 | Team Guide says "parabolic"; contract says Hann **symmetric** + log-parabola | **Contract wins**; the C++ follows it | — |
| P8 | `requirements.txt` unpinned, no `jsonschema`/`paho-mqtt` | Pinned, with both added [M] | done |
| P9 | `v1_reproducible` fails on a fresh clone: values differ by ≤ 9.9e-14 (float round-off between numpy/BLAS builds) | Patched test: byte-identical or within rtol 1e-9 → PASS [M] | done |
| P10 | `dataset_v2*` was git-ignored, but 8 tests + `make_test_data_h.py` need `dataset_v2_schema.json` | `.gitignore` fixed (only regenerable CSVs ignored); **commit the schema** (Task 10) | YES |
| P11 | `test_data.h` cites a v2 md5 that `main` doesn't reproduce | After P10: regenerate `test_data.h`, record the md5 | NO |
| P12 | Dataset row = 600 s [M]; live Fog input = 10.24 s, so K = 12 means 2 h vs ≈ 2 min | Jalon 3: dataset v3, one row = one telemetry. Now: "K = 12 provisional" | NO |

### 3.2 Simulation and firmware (Wokwi limits, CdC F.1)
| # | Problem | Fix | J2 |
|---|---|---|---|
| P13 | Wokwi sensors give hand-set values, "not realistic" (F.1); the MPU6050 can't produce a structural frequency | **Firmware vibration injection**, allowed as data generated by simulation with a documented source (F.2): `x = mpu_x + s_sim(t)`, `s_sim = A·sin(2π f_sim t + φ) + n(t)`, `f_sim = f0·(1 + α/100·(T − 20))·(1 − d)`, with f0 = 6.84 Hz, α = −0.10 %/°C, A_rms = 0.004 g, noise 0.0028 g rms (values from `gen_config.py`, assumptions). d comes from a separate damage potentiometer; flag bit 5 is set. **Shocks use the real sensor path** (accelX slider). Model accuracy on the Edge uses the **`test_data.h` replay** that F.6 recommends | **YES** |
| P14 | MPU6050 INT pin not simulated → wake-on-motion (D5) can't be shown | Demonstrate the 100 Hz hardware timer. Energy [E] = duty-cycle formula (F.7) with datasheet currents | doc |
| P15 | DHT22 reads block for several ms vs a 10 ms sampling period | Timer ISR → `vTaskNotifyGiveFromISR`; DHT22 in the lowest-priority task every 2 s; jitter log 60 s [I] | **YES** |
| P16 | F.5 example uses PubSubClient, which **publishes QoS 0 only**, so alerts can't be QoS 1 (E5 "QoS justifié") | `256dpi/MQTT` (`publish(…, retained, 1)` returns true only after PUBACK); only the comm task uses it | **YES** |
| P17 | MPU6050 noise (~400 µg/√Hz) is too high for real ambient vibration; the dataset's 4 mg signal is an assumption | Limitations box + `09_Materiel_reel/README.md`: ADXL355-class sensor, DS18B20 wall probe, power + enclosure; prices *pending* | doc |
| P26 | Every Wokwi ESP32 has the same MAC, so the MQTT client ID is always `equipe21-node1-1001`: two running copies knock each other off the broker (online/offline loop, seen 6 Dec) | Run one copy at a time (team and professor). Jalon 3: add a random suffix to the client ID | doc |
| P27 | `[STATS]` printed the free stack ×4: ESP-IDF FreeRTOS already counts it in bytes | Fixed 6 Dec (`printStats`). The 19:15 and 20:38 logs keep the ×4 values: divide by 4 | done |
| P28 | Wokwi's serial input did not reach the board on 6 Dec (`s`, `c` had no effect) | At 65 s the firmware prints `[STATS]` and captures the chronogram by itself (also without Wi-Fi) | done |
| P29 | With the broker down, an unsent alert is retried every 500 ms and each retry prints an `[ALERT q1] … ok=0` line (104 lines in IT-7) | Jalon 3: print the retry once, then only the final result | NO |

### 3.3 Network and security (CdC F.2, F.4)
| # | Problem | Fix | J2 |
|---|---|---|---|
| P18 | The browser Wokwi can't reach a broker on our PC; `host.wokwi.internal` (option D) is **paid** per F.4 | **Demo/public link = option A** (`broker.emqx.io`, team prefix, no credentials). **E5 security = option E**: our Docker Mosquitto with passwords + ACL, tested with `mosquitto_pub`/a paho emulator; option B (hosted TLS) if time allows. Option D only if a member's VS Code setup reaches `host.wokwi.internal` | **YES** |
| P19 | A demo password in the public Wokwi code would violate F.2 | Public Wokwi project has **no credentials** (`MODE_PUBLIC`). Credentials exist only in `secrets.h` (git-ignored; template `secrets.h.example` in the ZIP, as F.2 asks) | **YES** |
| P20 | On option A, anyone can publish to our topics, including a retained `cmd/model` | Fog validates every message (schema, `seq`, ranges) and logs rejects. Edge accepts `cmd/model` only if it passes schema + version checks. State it in the limitations box ("broker public partagé", F.8) | YES (doc) |
| P21 | Fog must receive the Wokwi data from the public broker | The Fog service subscribes to option A directly (read-only) **or** a Mosquitto bridge (`in` for telemetry/alert/status, `out 1` for `cmd/#`) | bonus |
| P22 | Latency through public broker/gateway isn't representative | F.7 method: round trip measured on the Edge clock only (Edge publishes, Fog answers), ≥ 100 repetitions, mean ± sd; network/Fog [M], Edge [I] | J3 |

### 3.4 Science and report
| # | Problem | Fix |
|---|---|---|
| P23 | Temperature slope sign taken from concrete; masonry towers often show frequency **rising** with temperature, 1–2 h lag [S: Saisi, Gentile, Ruccolo 2018; Azzara et al. 2020; Pellegrini et al.] | Compensation learned from data (sign-agnostic); Jalon 3 sensitivity at α > 0 |
| P24 | Decision IDs clash (Guide D1–D7 vs personal "D1–D8") | Guide D1–D7, team D8+, personal P1–P8, data DD-1..9 |
| P25 | The "int8" claim (CdC asks for an int8-quantized Edge model; trees exported by micromlgen are not int8) | Write "target" until applied (F.6 path 2 = TFLite int8 if claimed) |

---

## 4. Step-by-step run and verification

Run from the repo root. **bash** shown; **PowerShell**: `${PWD}` for `$PWD`, `python` for `python3`, `.venv\Scripts\Activate.ps1`; run `.sh` with Git Bash or WSL.

### Step 0: Python checks (5 min)
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r 02_Code_Source/requirements.txt
python3 02_Code_Source/ia/dataset_generation/generate_v2.py        # v2 CSV is regenerable, git-ignored
mkdir -p 03_Simulation/checks
python3 02_Code_Source/ia/tests/run_data_tests.py | tee 03_Simulation/checks/data_tests.log
python3 02_Code_Source/scripts/validate_contract.py | tee 03_Simulation/checks/it1_selftest.log
bash 02_Code_Source/scripts/run_it8_host.sh 0                       # needs g++ or Docker (uses gcc:14 image)
bash 02_Code_Source/scripts/run_all_checks.sh                       # all of the above + Edge logic + Fog engine + Wokwi sync
```
**Pass:**
- data tests 13/13 PASS (the 8 v2-schema tests need `dataset_v2_schema.json`, P10);
- validator: 28 PASS lines, exit 0;
- IT-8: `SUMMARY: 6 PASS…` and `SUMMARY: 38 PASS, 1 INFO, 0 FAIL`;
- `run_all_checks.sh`: `ALL CHECKS: 7 PASS, 0 FAIL` (`--broker` adds IT-6 + end-to-end: 9 PASS, Docker needed).

### Step 1a: public broker, option A (Wokwi in the browser, ≈ 15 min, BLOCKING)
Wokwi files are in `03_Simulation/` (copy of `02_Code_Source/edge/`, made by `sync_wokwi.sh`); setting up the project: §2b Task 1.

1. **Terminal A: watch the public broker (start first).**
   bash:
   ```bash
   D=03_Simulation/mqtt_logs/$(date +%F_%H%M)_public; mkdir -p "$D"; echo "$D"
   docker run --rm --init eclipse-mosquitto:2 mosquitto_sub -h broker.emqx.io -t 'm2i2a/equipe21/#' -v | tee "$D/sub_public.log"
   ```
   PowerShell:
   ```powershell
   $D = "03_Simulation\mqtt_logs\$(Get-Date -Format yyyy-MM-dd_HHmm)_public"; New-Item -ItemType Directory -Force $D | Out-Null; $D
   docker run --rm --init eclipse-mosquitto:2 mosquitto_sub -h broker.emqx.io -t 'm2i2a/equipe21/#' -v | Tee-Object -FilePath "$D\sub_public.log"
   ```
   (No `-it` here: a TTY breaks the pipe.) The folder name carries the date and minute, so each run records into a **new folder** (`tee` empties the file it writes: re-using a folder erases the previous capture).
2. **Start the simulation (▶) and wait ≈ 30 s.** Serial shows `WiFi OK`, `MQTT connected host=broker.emqx.io id=equipe21-node1-… status_ok=1 sub_ok=1`, then `[TEL] … f_hz=6.8…` every ≈ 10 s. **Type `t` in the serial monitor** (test alert) **or move the MPU6050 accelX slider** (real shock): `[ALERT q1] seq=N ok=1 …`. Terminal A shows `status … online`, the telemetry and the alerts.
3. **Terminal B: downlink, while the simulation runs** (PowerShell: escape the quotes, see Task 2).
   ```bash
   docker run --rm eclipse-mosquitto:2 mosquitto_pub -h broker.emqx.io -q 1 -r -t m2i2a/equipe21/building1/cmd/model -m '{"schema":1,"version":"edge-0.1.1","params":{}}'
   ```
   Serial prints `[RX] m2i2a/equipe21/building1/cmd/model {…}` then `[CMD] applied edge-0.1.1 …`. Send the same command with an **older** version (`edge-0.0.9`) → `[CMD] rejected: version not newer` (P20).
4. **Last Will.** Press Stop in Wokwi and wait ≈ 15 s. Terminal A shows `"state":"offline"`. Then Ctrl+C terminal A.
5. **Validate and clean the retained command.**
   ```bash
   python 02_Code_Source/scripts/validate_contract.py --log "$D/sub_public.log"     # $D = the folder printed in step 1
   docker run --rm eclipse-mosquitto:2 mosquitto_pub -h broker.emqx.io -r -n -t m2i2a/equipe21/building1/cmd/model
   ```
6. **Evidence:** `sub_public.log` (Terminal A), serial text in `03_Simulation/serial/task2_mqtt.txt`, a screenshot with `ok=1` and `[RX]`.

| Check | Pass when |
|---|---|
| Connect | `status_ok=1 sub_ok=1` |
| QoS 0 telemetry | `…/building1/telemetry {…}` lines in `sub_public.log` every ≈ 10 s |
| QoS 1 alert | `ok=1` on every `[ALERT q1]` line (rtt [I]); the alert appears in `sub_public.log` |
| Retained status + LWT | `online` at start; `offline` ≈ 15 s after Stop |
| Downlink | `[CMD] applied` for the newer version, `[CMD] rejected` for the older one |
| IT-1 | `0 rejected` (a rejected `cmd/model` line from a stranger on the public broker is acceptable) |

**Failure lines:**
- `lastError=-3` / stuck before `MQTT connected`: use `broker.hivemq.com` in `config.h` and in all commands (F.9).
- `MQTT.h: No such file`: `libraries.txt` must contain exactly `MQTT`.
- `returnCode=2`: client id rejected.
- `ok=0`: no PUBACK; paste ≈ 10 serial lines.
- `[CMD] rejected: malformed JSON` from PowerShell: quotes stripped (Task 2).

### Step 1b: secured broker, option E (Docker on the PC, 20 min)
Last run 6 Dec 2026 (6/6 PASS [M], evidence in `03_Simulation/mqtt_logs/2026-12-06_acl/` and `2026-12-06_e2e_local/`). To reproduce, from `02_Code_Source/`:
```bash
bash scripts/make_env.sh                 # .env (random passwords) + fog/mqtt/config/passwd, both git-ignored
docker compose up -d mosquitto           # config: fog/mqtt/config/{mosquitto.conf,acl}
bash scripts/test_broker_acl.sh          # IT-6: the tests below; saves broker.log, sub_local.log, tests.txt
bash scripts/test_e2e_local.sh           # emulated Edge -> broker -> Fog service -> viewer, + IT-1
```
| Test | Pass when |
|---|---|
| 1 anonymous, 2 wrong password | client error `Connection Refused: not authorised`; broker log shows the refusal |
| 3 edge21 → `fog/state`, 4 edge21 → `cmd/model`, 6 viewer21 → `cmd/model` | broker log `Denied PUBLISH from …`; **nothing** reaches the subscriber |
| 5 edge21 alert QoS 1 (`contract/examples/alert.json`) | the subscriber (fog21) gets it; IT-1 → 0 rejected |

This is the E5 / grid 3c evidence for authentication + ACL. The passwords never appear in the evidence (checked).
*Option D (only if a member's VS Code + `wokwigw` reaches `host.wokwi.internal`):* in `02_Code_Source/edge/`: `cp secrets.h.example secrets.h` (paste `EDGE_PASSWORD` from `.env`), `pio run -e local`, point `wokwi.toml` to `.pio/build/local/…` and uncomment `[net]`. Same checks as Step 1a, plus test 4 rejected for the real node.

### Step 2: contract freeze (Sabrina, 30 min)
Approve `contract/schemas/` and `contract/examples/`, and decide on the v3 proposals (`contract/README.md`):
1. clamp (P5);
2. flag bit 5;
3. `sim` block (P13 constants);
4. average 4 spectra per telemetry;
5. `resid_rel` + Fog thresholds in `params.json`;
6. dataset columns `fault_type`, `fault_sensor`, `d_true`;
7. decision IDs.

**Pass:** `python 02_Code_Source/scripts/validate_contract.py` exit 0 after any change.

### Step 3: firmware tasks (implemented in `02_Code_Source/edge/firmware.ino`, details in `edge/README.md`)
| Task | Prio | Trigger | Job | Stack |
|---|---|---|---|---|
| timer ISR | — | hw timer 100 Hz | `vTaskNotifyGiveFromISR(acq)` only | — |
| `acq` | 4 | notify | read MPU6050 X + `s_sim(t)` (P13) → 256 buffer → `qWin`; full queue → drop oldest, `overflow++` | 4 KB |
| `proc` | 3 | `qWin` | `compute_features()` (`edge/features_edge.h`); shock rule `peak_g ≥ 0.05 g` (assumption, same as dataset) or crack jump → buzzer, `micros()` latency [I]; flags; message → `qMsg` | 6 KB |
| `comm` | 2 | `qMsg` | the only MQTT user: telemetry QoS 0 every 4 windows, alert QoS 1 immediately, LWT, reconnect with backoff, `cmd/model` | 6 KB |
| `env` | 1 | every 2 s | DHT22 + both pots → mutex struct; error rules → flag bits 0–2 | 3 KB |

Build modes: `MODE_PUBLIC` (wokwi.com, option A, no credentials) and `MODE_LOCAL` (`secrets.h`). The on-device checks are §2b Tasks 1–5.

---

## 5. "Limites de la simulation" box: draft (CdC F.8), to adapt in the report
- **Hypotheses:**
  - The Edge runs our C++ firmware in Wokwi.
  - Vibration is generated in firmware from a documented physical model (flag bit 5).
  - Shocks are injected through the simulated MPU6050.
  - Temperature/crack are set with sliders.
  - The dataset is synthetic (generator, seed 2027), with Z24 used only for the temperature method (concrete bridge, not masonry).
- **Labelling:** model metrics, sizes, traffic and robustness [M]; inference time and Edge-side latency [I]; energy and cost [E].
- **Expected gaps on real hardware:**
  - The MPU6050 noise floor makes ambient frequency tracking unrealistic; an ADXL355-class sensor is required.
  - Real inference timing differs.
  - Wall temperature lags air temperature.
  - Network quality differs from the Wokwi gateway.
- **Threats to validity:**
  - synthetic data with an assumed temperature slope (sign may differ for masonry);
  - limited repetitions;
  - shared public broker (option A).
- **Path to real hardware:** see `09_Materiel_reel/README.md` (Planned).

---

## 6. Repository rules

- **Tree rule (CdC 7.1):** the root keeps exactly `00_Equipe` … `09_Materiel_reel` plus `README.md` and `.gitignore`; `02_Code_Source` keeps `edge/ fog/ cloud/ ia/` + README + `requirements.txt` + `docker-compose.yml`. Our additions (`contract/`, `scripts/`) sit inside `02_Code_Source`.
- `08_Startup/` is kept with a README only (Research pathway: Startup dossier not concerned, CdC 7.1 "si concerné").
- Secrets (`.env`, `passwd`, `secrets.h`) are git-ignored; only the `*.example` templates are committed (F.2).
- The professor's 4 files and `desktop.ini` may sit at the root on our PCs; they are git-ignored, so the pushed root still follows the tree rule.
- The final ZIP must stay ≤ 20 MB, with no `.exe` and no passwords.
