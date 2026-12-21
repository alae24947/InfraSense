# Cloud API image (B4 Kaouther, fixed in D6). Build context = 02_Code_Source (see docker-compose.yml).
# Layout inside the image mirrors the repo, so main.py finds database/ and the contract validator:
#   /app/cloud/api/main.py  /app/cloud/database/db.py  /app/contract/  /app/scripts/validate_contract.py
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY cloud/requirements.txt cloud/requirements.txt
RUN pip install -r cloud/requirements.txt
COPY contract ./contract
COPY scripts/validate_contract.py ./scripts/validate_contract.py
COPY cloud/api/main.py ./cloud/api/main.py
COPY cloud/database/db.py ./cloud/database/db.py
EXPOSE 8000
CMD ["uvicorn", "main:app", "--app-dir", "cloud/api", "--host", "0.0.0.0", "--port", "8000"]
