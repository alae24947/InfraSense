# Fog service image. Build context = 02_Code_Source (see docker-compose.yml).
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
# fog_service.py resolves SRC = parent of fog/, then needs scripts/, contract/ and ia/data_preprocessing/ (features.py)
COPY contract ./contract
COPY scripts ./scripts
COPY fog ./fog
COPY ia/data_preprocessing ./ia/data_preprocessing
# .env is NOT copied: it is mounted read-only at /app/.env by docker-compose (load_env reads SRC/.env)
CMD ["python", "fog/service/fog_service.py", "--local"]
