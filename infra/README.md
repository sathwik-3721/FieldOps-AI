# Deploying FieldOps AI to Cloud Run

One Cloud Run service runs everything: the FastAPI API, the Gemini Live WebSocket (`/ws/voice`) and the built PWA. Gemini runs on Vertex AI under the service's default service account, so there are no API keys. Postgres is hosted on Neon, outside GCP, which keeps the GCP footprint to Vertex AI plus Cloud Run.

| File | Purpose |
|---|---|
| [`../Dockerfile`](../Dockerfile) | Two-stage build. Node builds the PWA; Python 3.11 with uv runs uvicorn on `$PORT`. |
| [`../.gcloudignore`](../.gcloudignore), [`../.dockerignore`](../.dockerignore) | Keep `.env`, `infra/cloudrun.env.yaml`, `node_modules`, tests and docs out of the upload and the image. |
| [`provision.sh`](provision.sh) | One-time project setup: enables the APIs and grants the IAM roles. Idempotent. |
| [`deploy.sh`](deploy.sh) | Optionally seeds Neon, then deploys from source and checks `/health`. |
| [`cloudrun.env.example.yaml`](cloudrun.env.example.yaml) | Template for the service's environment. Your filled-in copy, `cloudrun.env.yaml`, is gitignored. |

Run the scripts from the repo root in Git Bash, macOS or Linux. Both default to project `feildops-516712` and region `us-central1`; override them with `PROJECT_ID=... REGION=...`. They pass `--project` explicitly and never change your active gcloud configuration.

## Before you start

- `gcloud` is installed and logged in (`gcloud auth login`) as an account that can enable APIs and edit IAM on the project.
- Billing is linked to the project.
- `uv` is installed. `deploy.sh --seed` uses it to seed Neon from your machine.
- Docker is **not** required: Cloud Build builds the image.

## 1. Create the database (Neon)

1. Create a free Neon project at [neon.tech](https://neon.tech) and pick a US East region, the closest to `us-central1`. Neon lists its regions by the cloud it runs on (for example "AWS US East 2"), but it hosts the database for you: you don't need an AWS account.
2. Copy the **direct** connection string, not the pooled `-pooler` host. With one Cloud Run instance, pooling adds nothing, and psycopg's prepared statements can conflict with PgBouncer.
3. Change the scheme to the SQLAlchemy driver form and keep `sslmode=require`:
   ```
   postgresql+psycopg://USER:PASSWORD@ep-xxxx.us-east-2.aws.neon.tech/neondb?sslmode=require
   ```

## 2. Provision the GCP project (once)

```bash
bash infra/provision.sh
```

The script shows what it will change and asks before doing it:
- It enables `run`, `cloudbuild`, `artifactregistry` and `aiplatform`.
- It grants the default compute service account `roles/aiplatform.user`, so the service can call Gemini.
- It grants the same account `roles/run.builder`, which source deploys use for the build on newer projects.

Set budget alerts (for example $50 and $90) under **Billing > Budgets & alerts** in the console. The script doesn't do this.

## 3. Configure the service

```bash
cp infra/cloudrun.env.example.yaml infra/cloudrun.env.yaml
```

Set `DATABASE_URL` to the Neon string from step 1. The remaining defaults match local development:
- `gemini-3.5-flash` on `global`
- `gemini-live-2.5-flash-native-audio` on `us-central1`

## 4. Deploy

```bash
bash infra/deploy.sh --seed     # first time: create tables + demo data in Neon, then deploy
bash infra/deploy.sh            # later deploys
```

The first build takes about 5–8 minutes. The script prints the service URL and the `/health` response:

```json
{"status": "ok", "db": "connected", "gemini_mode": "vertex"}
```

- Technician: `https://<service-url>/`
- Supervisor: `https://<service-url>/#/supervisor`

Microphone access (push-to-talk and hands-free) needs HTTPS, which Cloud Run provides. On a phone, open the URL and allow the microphone when asked.

### Why these flags

| Flag | Reason |
|---|---|
| `--max-instances=1` | ADK sessions and the live-voice write-gate turn counter are in memory, so every request must reach the same instance. |
| `--timeout=3600`, `--session-affinity` | Live voice WebSockets stay open for up to 60 minutes on the same instance. |
| `--min-instances=0` | Costs nothing while idle. A cold start (ADK import plus Neon waking up) takes about 10–20 s. |
| `--cpu-boost` | Shortens that cold start. |
| `--allow-unauthenticated` | Demo identities are sent as headers (`tech-01`, `sup-01`). Anyone with the URL can use the demo, so keep the data disposable. |

## During judging

Keep one instance warm so the first request isn't a cold start:

```bash
MIN_INSTANCES=1 bash infra/deploy.sh
```

Afterwards, scale back to zero:

```bash
gcloud run services update fieldops-ai --min-instances=0 --project=feildops-516712 --region=us-central1
```

## Troubleshooting

| Symptom | Check |
|---|---|
| Build fails | The Cloud Build log link printed by `gcloud`. Missing permissions on newer projects usually mean `roles/run.builder`; re-run `provision.sh`. |
| `/health` returns 503, `db: unavailable` | `DATABASE_URL`: the `postgresql+psycopg://` scheme, `sslmode=require`, and the direct (non-pooled) host. |
| Agent or photo check errors with 403 / `PERMISSION_DENIED` | The compute service account lacks `roles/aiplatform.user`; re-run `provision.sh`. |
| Hands-free voice won't connect | The page must be on `https://` (it then uses `wss://`), and `GEMINI_LIVE_LOCATION` must be a region, not `global`. |
| Anything else | `gcloud run services logs read fieldops-ai --project=feildops-516712 --region=us-central1 --limit=50` |

## Tearing down

```bash
gcloud run services delete fieldops-ai --project=feildops-516712 --region=us-central1
```

Delete the Neon project from the Neon console. Source deploys also leave images in the `cloud-run-source-deploy` Artifact Registry repository; delete it from the console to stop storage charges.
