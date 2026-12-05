#!/usr/bin/env bash
# One-time GCP provisioning for FieldOps AI on Cloud Run. Safe to re-run (every step is idempotent).
#
#   bash infra/provision.sh            # asks before changing anything
#   bash infra/provision.sh --yes      # no prompt
#   PROJECT_ID=my-proj bash infra/provision.sh
#
# What it does:
#   1. Enables Cloud Run, Cloud Build, Artifact Registry and Vertex AI on the project.
#   2. Grants the default compute service account:
#        roles/aiplatform.user  - the running service calls Gemini on Vertex AI
#        roles/run.builder      - `gcloud run deploy --source` builds with this account on newer projects
# It never touches your active gcloud configuration: every command passes --project.
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-feildops-516712}"
REGION="${REGION:-us-central1}"
APIS=(run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com aiplatform.googleapis.com)
ROLES=(roles/aiplatform.user roles/run.builder)

command -v gcloud >/dev/null || { echo "gcloud is not installed or not on PATH." >&2; exit 1; }

account="$(gcloud config get-value account 2>/dev/null || true)"
[[ -n "$account" ]] || { echo "Not logged in. Run: gcloud auth login" >&2; exit 1; }

project_num="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
compute_sa="${project_num}-compute@developer.gserviceaccount.com"

cat <<EOF
FieldOps provisioning
  account          $account
  project          $PROJECT_ID ($project_num)
  region           $REGION (used by deploy.sh)
  enable APIs      ${APIS[*]}
  grant roles      ${ROLES[*]}
                   to $compute_sa
EOF

if [[ "${1:-}" != "--yes" ]]; then
  read -r -p "Proceed? [y/N] " answer
  [[ "$answer" =~ ^[Yy]$ ]] || { echo "Nothing changed."; exit 0; }
fi

echo "==> Enabling APIs (can take a minute or two)"
gcloud services enable "${APIS[@]}" --project="$PROJECT_ID"

for role in "${ROLES[@]}"; do
  echo "==> Granting $role"
  gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:${compute_sa}" --role="$role" --condition=None --quiet >/dev/null
done

cat <<EOF

Done. Next:
  1. cp infra/cloudrun.env.example.yaml infra/cloudrun.env.yaml   and set DATABASE_URL (Neon)
  2. bash infra/deploy.sh --seed
Recommended (not done by this script):
  - Budget alerts at \$50 and \$90: Billing > Budgets & alerts in the console.
  - Local dev quota project: gcloud auth application-default set-quota-project $PROJECT_ID
EOF
