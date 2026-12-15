# --- Stage 1: Build React/Vite frontend ---
FROM node:20-slim AS frontend-builder

WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
# Empty VITE_API_BASE_URL makes the frontend call the same Cloud Run origin (zero CORS issues).
ENV VITE_API_BASE_URL=""
RUN npm run build

# --- Stage 2: Python backend + Playwright Chromium + Xvfb runtime ---
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PORT=8080 \
    WTA_CLOUD_CONTAINER=1 \
    DATABASE_PATH=/tmp/web_testing_assistant.db

WORKDIR /app

# Install Xvfb so Playwright `headless=False` runs cleanly on Linux cloud containers.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    xvfb \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt backend/requirements.txt
COPY runner/requirements.txt runner/requirements.txt
RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir -r backend/requirements.txt \
    && python -m playwright install --with-deps chromium

COPY backend/ backend/
COPY runner/ runner/
COPY demo_site/ demo_site/
COPY deploy/ deploy/
COPY --from=frontend-builder /build/frontend/dist frontend/dist

EXPOSE 8080

CMD ["sh", "-c", "exec xvfb-run --auto-servernum --server-args='-screen 0 1280x1024x24' python -m uvicorn deploy.cloudrun_app:app --host 0.0.0.0 --port ${PORT:-8080}"]
