# Cloud: dashboard (D7)

Streamlit app, port 8501. Sections in the agreed order:
1. state of each building (coloured), last decision time, Edge online/offline; after a dashboard restart, until the next live decision, the last decision stored in the Cloud (`/api/etat`), labelled as such;
2. latest alerts (newest first), with the Edge `detector` (`rule`, `model`, `both`: the alarm is rule OR model since Jalon 3 option B);
3. history: `f_comp_hz` / `f_med_hz` lines + state step chart (a state jumps, it does not slide), local time; a gap of more than 2 min without decision breaks the lines;
4. layers and model versions (Edge fw/model, Fog `model_version`, Cloud `X-Model-Version`).

Data: MQTT as `viewer21` (read-only ACL) for the live `fog/state`, `status`, `alert` (no polling); Cloud API for `/health`,
`/api/modele/latest`, and the stored data: history (`/api/historique`), alerts (`/api/alertes`, merged with the live ones,
duplicates removed) and the layers (`/api/couches`: last known Edge fw/model while a node is offline). So a dashboard restart
loses no history; if the API is down, the history falls back to what MQTT delivered since the start.
Health: `/_stcore/health` (compose healthcheck, `scripts/test_e2e_docker.sh`).

Run: `cd 02_Code_Source && docker compose up -d --build dashboard` then http://localhost:8501
Screenshots for the report: 03_Simulation/screenshots/dashboard_*.png [M]