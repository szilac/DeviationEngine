FROM node:22-slim AS frontend

WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends gcc curl \
    && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock \
    && python -m spacy download en_core_web_sm

COPY backend/app/ ./app/
COPY backend/resources/ ./resources/
COPY --from=frontend /build/dist /frontend/dist

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DEVIATION_IN_DOCKER=1
EXPOSE 8000

ENTRYPOINT ["/bin/sh", "-c", "python -m app.seed --if-empty || true; exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
