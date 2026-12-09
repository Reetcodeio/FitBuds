FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_ENV=production \
    RECOGNIZER=off
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY api api
COPY scripts scripts
COPY data data
COPY ml/labels.json ml/labels.json
COPY addons_web addons_web
COPY preview preview
COPY deploy/supabase-ca.crt deploy/supabase-ca.crt

USER 10001:10001
CMD ["sh", "-c", "exec uvicorn api.tracker:app --host 0.0.0.0 --port \"${PORT:-8000}\" --workers 1 --no-access-log"]
