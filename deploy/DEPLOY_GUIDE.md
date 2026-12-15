# A-to-Z CI/CD & Deployment Guide

This project includes:
- **GitHub Actions CI** (`.github/workflows/ci.yml`) running automatically on every push and PR to `main`.
- **Path A — Cloudflare Quick Tunnel (`cloudflared`)** for instant, \$0, zero-card live demos backed by your local RTX 4060 + native visible Chromium + Ollama.
- **Path B — Google Cloud Run (Gen 2 Docker)** (`Dockerfile`, `deploy/cloudrun_app.py`, `.github/workflows/deploy-cloudrun.yml`) for a unified cloud HTTPS URL serving the React UI, FastAPI backend, `/demo/v1/` & `/demo/v2/`, and Playwright Chromium under Xvfb.

---

## 1. GitHub Actions CI (Already Wired)

Every push or pull request to `main` runs 4 checks in `.github/workflows/ci.yml`:
1. **`repo-hygiene`:** Blocks committed `.env`, `*.db`/`*.sqlite`, and leaked API key prefixes (`gsk_`, `sk-or-v1-`, `AIzaSy`, `ghp_`).
2. **`backend-tests`:** Runs `python -m pytest backend runner -v` on Python 3.12.
3. **`frontend-build`:** Runs `npm ci` and `npm run build` (`tsc --noEmit && vite build`) on Node 20.
4. **`browser-smoke`:** Starts the built frontend preview server, launches Playwright Chromium under `xvfb-run`, and executes real headed inspection tests (`runner/test_inspection.py`).

Add a live badge to the top of `README.md` (replace `<OWNER>/<REPO>`):
```markdown
![CI](https://github.com/<OWNER>/<REPO>/actions/workflows/ci.yml/badge.svg)
```

---

## 2. Path A — Instant \$0 Live Demo via Cloudflare Quick Tunnel (Recommended for Grading Demos)

Best for Week 13 demos because it requires **no credit card**, keeps **native visible Chromium**, uses your **RTX 4060 Ollama (or free Groq/Gemini)**, and can reach **localhost** instructor websites.

### Step 1: Install `cloudflared` (Windows PowerShell)
```powershell
winget install --id Cloudflare.cloudflared
```

### Step 2: Start Backend + Frontend Locally
**Terminal 1 (Backend):**
```powershell
$env:MODEL_PROVIDER = "ollama"
$env:PLANNER_MODEL = "deepseek-r1:8b"
$env:CODER_MODEL = "qwen3:8b"
$env:OLLAMA_NUM_CTX = "8192"
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

**Terminal 2 (Frontend — Vite proxies `/sessions`, `/inspections`, `/assistant` to port `8000`):**
```powershell
cd frontend
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```
*(Tip: If Phase 2 routes like `/code`, `/executions`, `/maintenance`, `/artifacts` are also called from the tunneled browser, either proxy those paths in `frontend/vite.config.ts` OR serve the built frontend directly from `deploy.cloudrun_app:app` on port `8000` and tunnel port `8000` instead!)*

**Single-Port Tunnel Shortcut (Zero Proxy Issues — Recommended):**
```powershell
# Build frontend once, then serve UI + ALL API routes from port 8000:
cd frontend; npm.cmd run build; cd ..
python -m uvicorn deploy.cloudrun_app:app --host 127.0.0.1 --port 8000
```

### Step 3: Open the Public HTTPS Tunnel
**Terminal 3:**
```powershell
cloudflared tunnel --url http://127.0.0.1:8000
```
Cloudflare immediately prints a temporary public URL like `https://random-words.trycloudflare.com`. Press `Ctrl+C` when your demo ends to close the tunnel immediately.

---

## 3. Path B — Full A-to-Z Google Cloud Run Deployment

> **Free-Tier Cost Reality:** Cloud Run requires a Google Cloud billing account (card on file), but staying in **Tier 1 regions (`us-central1`)** with `--min-instances=0 --max-instances=1` gives **2 million requests, 180,000 vCPU-seconds, and 360,000 GiB-seconds free every month**—easily covering a student project demo. Always set a **\$1 budget alert** in Step A!
>
> **Important Cloud Notes:**
> - Cloud Run has no GPU, so it **must** use a free-tier cloud LLM provider (`MODEL_PROVIDER=groq`, `gemini`, `openrouter`, or `qwen`) rather than local Ollama.
> - Cloud Run's container disk (`/tmp/web_testing_assistant.db`) stays alive while the instance is warm (~15 min idle) and resets cleanly on cold starts.
> - Because `runner/conftest_template.py` launches Chromium inside an isolated `python -I` child process, if Chromium reports a sandbox error during **test execution** inside Cloud Run, add `args=["--no-sandbox", "--disable-dev-shm-usage"]` to `playwright.chromium.launch(...)` in `runner/conftest_template.py` when `os.environ.get("WTA_CLOUD_CONTAINER") == "1"` (and include `"WTA_CLOUD_CONTAINER"` in `runner/executor.py`'s `_ENV_ALLOWLIST`). Inspection already injects these flags automatically via `deploy/cloudrun_app.py`.

### Step A — Create Project & Set a \$1 Budget Alert
1. Go to [Google Cloud Console](https://console.cloud.google.com/) and create a project (e.g. `wta-phase2-demo`).
2. Link a billing account, then go to **Billing -> Budgets & alerts -> Create budget**, set **Target amount = \$1**, and enable email alerts at 50% and 100%.
3. Install the Google Cloud CLI on Windows:
   ```powershell
   winget install --id Google.CloudSDK
   gcloud auth login
   gcloud config set project wta-phase2-demo
   ```

### Step B — Enable Required GCP APIs & Artifact Registry
```powershell
$PROJECT_ID = "wta-phase2-demo"
$REGION = "us-central1"

gcloud services enable `
  run.googleapis.com `
  cloudbuild.googleapis.com `
  artifactregistry.googleapis.com `
  secretmanager.googleapis.com

gcloud artifacts repositories create wta `
  --repository-format=docker `
  --location=$REGION `
  --description="Web Testing Assistant container images"
```

### Step C — Store Your Free-Tier LLM API Key in Secret Manager (Never in Git!)
Get a free API key from **Groq** (`console.groq.com`), **Google AI Studio** (`aistudio.google.com`), or **OpenRouter** (`openrouter.ai`), then store it securely:
```powershell
# Replace YOUR_FREE_API_KEY with your actual free-tier key (Groq / Gemini / OpenRouter / Qwen)
"YOUR_FREE_API_KEY" | gcloud secrets create wta-model-api-key --data-file=-

# Grant Cloud Run's default runtime service account read access to this secret
$PROJECT_NUMBER = gcloud projects describe $PROJECT_ID --format="value(projectNumber)"
gcloud secrets add-iam-policy-binding wta-model-api-key `
  --member="serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" `
  --role="roles/secretmanager.secretAccessor"
```

### Step D — (Optional) Test the Docker Container Locally First
```powershell
docker build -t wta-cloudrun .
docker run --rm -p 8080:8080 `
  -e MODEL_PROVIDER=groq `
  -e MODEL_API_KEY="YOUR_FREE_API_KEY" `
  -e PLANNER_MODEL="openai/gpt-oss-120b" `
  -e CODER_MODEL="openai/gpt-oss-120b" `
  wta-cloudrun
```
Open `http://localhost:8080` (UI), `http://localhost:8080/healthz`, and `http://localhost:8080/demo/v1/`!

### Step E — Build & Deploy to Google Cloud Run (One Command)
```powershell
$IMAGE = "${REGION}-docker.pkg.dev/${PROJECT_ID}/wta/web-testing-assistant:latest"

# Build container remotely in Cloud Build (no local Docker required!)
gcloud builds submit --tag $IMAGE .

# Deploy on Gen 2 with 2 GiB RAM, scale-to-zero, max 1 instance
gcloud run deploy web-testing-assistant `
  --image=$IMAGE `
  --region=$REGION `
  --execution-environment=gen2 `
  --memory=2Gi `
  --cpu=2 `
  --min-instances=0 `
  --max-instances=1 `
  --concurrency=5 `
  --timeout=300 `
  --allow-unauthenticated `
  --set-env-vars="MODEL_PROVIDER=groq,PLANNER_MODEL=openai/gpt-oss-120b,CODER_MODEL=openai/gpt-oss-120b,WTA_CLOUD_CONTAINER=1,DATABASE_PATH=/tmp/web_testing_assistant.db" `
  --set-secrets="MODEL_API_KEY=wta-model-api-key:latest"
```

### Step F — Verify Your Live Cloud Deployment
Cloud Run prints your HTTPS URL, e.g. `https://web-testing-assistant-xxxxx-uc.a.run.app`:
- Health check: `https://<YOUR_URL>/healthz` -> `{"status":"ok","mode":"cloudrun"}`
- Main Web UI: `https://<YOUR_URL>/`
- Swagger API Docs: `https://<YOUR_URL>/docs`
- Built-in Mock Demo Sites (ready to inspect right inside the app!):
  - Baseline v1: `https://<YOUR_URL>/demo/v1/`
  - Modified v2 (clear rename + ambiguous dual buttons + `?bug=1`): `https://<YOUR_URL>/demo/v2/`

### Step G — (Optional) Wire GitHub Actions Automatic CD (`.github/workflows/deploy-cloudrun.yml`)
To deploy directly from the **GitHub Actions** tab without static JSON keys:
1. Create a Workload Identity Pool & Provider in GCP linked to your GitHub repo (`<OWNER>/<REPO>`), plus a deploy service account with roles `roles/run.admin`, `roles/cloudbuild.builds.editor`, `roles/artifactregistry.writer`, and `roles/iam.serviceAccountUser`.
2. In GitHub: **Repo Settings -> Secrets and variables -> Actions -> New repository secret**, add:
   - `GCP_PROJECT_ID` (e.g. `wta-phase2-demo`)
   - `GCP_WIF_PROVIDER` (`projects/<NUM>/locations/global/workloadIdentityPools/.../providers/...`)
   - `GCP_SERVICE_ACCOUNT` (`github-deploy@wta-phase2-demo.iam.gserviceaccount.com`)
3. Open **GitHub -> Actions -> Deploy to Google Cloud Run -> Run workflow**!

### Step H — Teardown After Demo (Keep Cost Strictly \$0)
```powershell
gcloud run services delete web-testing-assistant --region=$REGION --quiet
gcloud artifacts repositories delete wta --location=$REGION --quiet
```
