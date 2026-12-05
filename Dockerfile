# FieldOps AI: one Cloud Run container that serves the FastAPI API, the Gemini Live WebSocket
# and the built PWA. Built by Cloud Build via `gcloud run deploy --source .` (see infra/README.md).

# ---- Stage 1: build the React PWA ---------------------------------------------------------------
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- Stage 2: Python runtime ----------------------------------------------------------------------
FROM python:3.11-slim AS runtime
COPY --from=ghcr.io/astral-sh/uv:0.11.29 /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:${PATH}"

WORKDIR /app

# Dependencies first (cached layer). The project itself is not installed: the app runs from /app,
# which is on sys.path for both uvicorn and `python -m app.seed`.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app/ app/
COPY agents/ agents/
COPY --from=web /web/dist frontend/dist

RUN useradd --create-home --uid 10001 fieldops
USER fieldops

# Cloud Run injects PORT (8080). Proxy headers so request.url reflects https behind the front end.
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*'"]
