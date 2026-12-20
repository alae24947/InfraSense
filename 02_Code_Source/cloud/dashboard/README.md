# Cloud: dashboard (D7)

Streamlit app, port 8501. Sections in the order Sabrina asked:
1. state of each building (coloured), last decision time, Edge online/offline;
2. latest alerts (newest first);
3. history: `f_comp_hz` / `f_med_hz` line + state area chart;
4. layers and model versions (Edge fw/model, Fog `model_version`, Cloud `X-Model-Version`).

Data: MQTT as `viewer21` (read-only ACL) for `fog/state`, `status`, `alert`; Cloud API for `/health` and `/api/modele/latest`.
The API has no fog-state or status route yet, hence MQTT. When Kaouther adds `/api/statuts`, only the data layer of `app.py` changes.

Run: `cd 02_Code_Source && docker compose up -d --build dashboard` then http://localhost:8501
Screenshots for the report: 03_Simulation/screenshots/dashboard_*.png [M]