FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY cloud/api/requirements.txt .
RUN pip install -r requirements.txt
COPY cloud/api/main.py .
COPY cloud/database/db.py /database/db.py
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
