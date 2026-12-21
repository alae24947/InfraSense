# Cloud: API (B4 Kaouther, D6/D7/D9 Sabrina)

FastAPI service, SQLite storage (`../database/db.py`). Routes, bodies and error codes: `../../contract/README.md`, section "Cloud REST API".

```bash
python -m pip install -r 02_Code_Source/cloud/api/requirements.txt
CLOUD_API_KEY=dev DB_PATH=cloud.db MODEL_DIR=02_Code_Source/cloud/models \
  uvicorn main:app --app-dir 02_Code_Source/cloud/api --port 8000          # docs: http://localhost:8000/docs
python -m pytest -q 02_Code_Source/cloud/api/tests                        # 18 tests [M]
python 02_Code_Source/scripts/test_api_refus.py --inprocess               # D10: 401 without / with a wrong key
```
In Docker: service `cloud` of `../../docker-compose.yml` (image `../Dockerfile`), port 8000, database in the `cloud-data` volume, models in `cloud/models/` (host).

- **Security:** `X-API-Key` on every route except `/health` (401 otherwise); bodies checked against the contract (422).
- **No duplicates (D6):** `X-Message-Id` unique + (bldg, seq, ts_ms) unique; a resend answers `duplicate: true`.
- **Tests:** `tests/test_api.py` (pytest, contract examples as bodies); `../../scripts/test_fog_cloud_chain.py` (real API + Fog code, Cloud outage, model update); `../../scripts/test_cloud_restart.sh` (Docker, Cloud stopped 2 min).
