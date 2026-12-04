# syntax=docker/dockerfile:1

# --------------------------------------------------------------------------
# Frontend: build the Quasar SPA and hand the static files to the runtime image
# --------------------------------------------------------------------------
FROM node:22-alpine AS frontend

WORKDIR /frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

# --------------------------------------------------------------------------
# Runtime: Python + FastAPI, serving both the API and the SPA
# --------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN groupadd --system app && useradd --system --gid app --create-home app

COPY pyproject.toml README.md ./
COPY app ./app
COPY scripts ./scripts
COPY migrations ./migrations
COPY alembic.ini ./
# The metrics page reads the committed evaluation report.
COPY eval/report.json ./eval/report.json

RUN pip install ".[postgres]" \
    && mkdir -p /data/storage /app/frontend \
    && chown -R app:app /app /data

COPY --from=frontend --chown=app:app /frontend/dist ./frontend/dist

USER app

ENV DI_DATABASE_URL=sqlite:////data/app.db \
    DI_STORAGE_DIR=/data/storage \
    DI_ENVIRONMENT=production \
    DI_AUTO_CREATE_SCHEMA=true \
    DI_SPA_DIR=/app/frontend/dist

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/healthz', timeout=3)"

# Render (and most PaaS) inject PORT; locally it defaults to 8000.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
