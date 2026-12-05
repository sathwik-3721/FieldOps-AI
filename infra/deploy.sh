#!/usr/bin/env bash
# Build and deploy FieldOps AI to Cloud Run from source (Cloud Build uses the root Dockerfile).
#
#   bash infra/deploy.sh                 # deploy
#   bash infra/deploy.sh --seed          # seed the Neon database first (idempotent), then deploy
#   MIN_INSTANCES=1 bash infra/deploy.sh # keep one instance warm during judging (costs more)
#
# Env overrides: PROJECT_ID, REGION, SERVICE, ENV_FILE, MIN_INSTANCES.
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-feildops-516712}"
REGION="${REGION:-us-central1}"
SERVICE="${SERVICE:-fieldops-ai}"
ENV_FILE="${ENV_FILE:-infra/cloudrun.env.yaml}"
MIN_INSTANCES="${MIN_INSTANCES:-0}"

cd "$(dirname "$0")/.."

command -v gcloud >/dev/null || { echo "gcloud is not installed or not on PATH." >&2; exit 1; }
[[ -f "$ENV_FILE" ]] || {
  echo "Missing $ENV_FILE. Copy infra/cloudrun.env.example.yaml to it and set DATABASE_URL." >&2
  exit 1
}
if grep -Eq 'USER:PASSWORD|ep-EXAMPLE' "$ENV_FILE"; then
  echo "$ENV_FILE still has the placeholder DATABASE_URL. Paste your Neon connection string." >&2
  exit 1
fi

database_url="$(sed -nE 's/^DATABASE_URL:[[:space:]]*"?([^"]*)"?[[:space:]]*$/\1/p' "$ENV_FILE")"
[[ "$database_url" == postgresql+psycopg://* ]] || {
  echo "DATABASE_URL must start with postgresql+psycopg:// (got: ${database_url%%://*}://...)." >&2
  exit 1
}

if [[ "${1:-}" == "--seed" ]]; then
  echo "==> Seeding the database in $ENV_FILE (creates tables, inserts demo rows; safe to re-run)"
  DATABASE_URL="$database_url" uv run python -m app.seed
fi

echo "==> Deploying $SERVICE to $PROJECT_ID / $REGION (min instances: $MIN_INSTANCES)"
# --max-instances=1: ADK sessions and the live-voice turn counter live in memory on one instance.
# --timeout=3600 + --session-affinity: Gemini Live WebSockets stay open on the same instance.
gcloud run deploy "$SERVICE" \
  --source . \
  --project="$PROJECT_ID" \
  --region="$REGION" \
  --env-vars-file="$ENV_FILE" \
  --min-instances="$MIN_INSTANCES" \
  --max-instances=1 \
  --cpu=1 \
  --memory=1Gi \
  --timeout=3600 \
  --session-affinity \
  --cpu-boost \
  --allow-unauthenticated \
  --quiet

url="$(gcloud run services describe "$SERVICE" --project="$PROJECT_ID" --region="$REGION" --format='value(status.url)')"
echo "==> Deployed: $url"

echo "==> Health check"
if curl -fsS --max-time 60 "$url/health"; then
  echo
  echo "Open $url (technician) and $url/#/supervisor (supervisor)."
else
  echo
  echo "Health check failed. Logs: gcloud run services logs read $SERVICE --project=$PROJECT_ID --region=$REGION --limit=50" >&2
  exit 1
fi
