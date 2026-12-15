# Cloud API image (B4, Kaouther). Build context = 02_Code_Source.
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY cloud/requirements.txt .
RUN pip install -r requirements.txt
COPY cloud/api ./api
EXPOSE 8000
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
