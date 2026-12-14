# Human-in-the-Loop Web Testing Assistant

The assistant inspects a web page, drafts test cases with the tester, and turns
the approved cases into Playwright Page Object Model code. It runs only code a
human has approved, and helps repair the tests when the site changes. A human
approves every important step, and the server enforces those approvals.

| Document | Contents |
|---|---|
| [design/phase2-architecture.md](design/phase2-architecture.md) | Components, data model, version lifecycle, approval gates, flows, telemetry and the full Phase 2 API |
| [design/model-and-hardware-limits.md](design/model-and-hardware-limits.md) | Supported models, limits built into the code, tested hardware, measured latency and tokens |
| [design/storage-and-scope.md](design/storage-and-scope.md) | Phase 1: inspection, tester scope and clarification design |

## Requirements

| Tool | Tested version | Used for |
|---|---|---|
| Python | 3.14 | Backend, Playwright runner, tests |
| Node.js with npm | 22 | Frontend |
| Ollama | 0.30 | Local models (or use a free-tier API, see below) |

The commands below are for **PowerShell on Windows**, in a desktop session so
Playwright can open its visible Chromium window. Run them from the project root.

## 1. Set up once

```powershell
python -m venv .venv
```
```powershell
.\.venv\Scripts\Activate.ps1
```
```powershell
python -m pip install -r backend/requirements.txt
```
```powershell
python -m playwright install chromium
```

Run `.\.venv\Scripts\Activate.ps1` again in every new terminal that runs Python.
If PowerShell blocks the script, call `.\.venv\Scripts\python.exe` directly
instead of `python`.

Install the frontend packages:

```powershell
npm.cmd ci --prefix frontend
```

## 2. Choose the models

**Local Ollama (default, offline).** Pull the default planner and coder models:

```powershell
ollama pull deepseek-r1:8b
```
```powershell
ollama pull qwen3:8b
```

If you'd rather use one model for both agents (better on GPUs with less memory),
set this in the backend terminal before starting it:

```powershell
$env:MODEL_NAME = "qwen3:14b"
```

**Free-tier API instead.** Set the provider and its key in the backend terminal
only. Never put keys in files:

```powershell
$env:MODEL_PROVIDER = "groq"
```
```powershell
$env:GROQ_API_KEY = "<your key>"
```

| Variable | Default | Purpose |
|---|---|---|
| `MODEL_PROVIDER` | `ollama` | `ollama`, `groq`, `openrouter`, `gemini`, `qwen` or `openai_compatible` |
| `PLANNER_MODEL` / `CODER_MODEL` | provider default | Model per agent |
| `MODEL_NAME` | — | One model for both agents (`TEST_CASE_MODEL` from Phase 1 still works) |
| `OLLAMA_URL` | `http://127.0.0.1:11434/api/chat` | Local Ollama endpoint |
| `OLLAMA_NUM_CTX` / `OLLAMA_NUM_PREDICT` | 16384 / per agent | Context window and output budget |
| `MODEL_BASE_URL` / `MODEL_API_KEY` | — | For `openai_compatible` |
| `DATABASE_PATH` | `storage/web_testing_assistant.db` | SQLite file (relative paths start at the project root) |
| `FRONTEND_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Allowed browser origins (CORS) |

See [model-and-hardware-limits.md](design/model-and-hardware-limits.md) for model
sizes, memory needs and rate limits.

## 3. Run

Use three terminals: one each for the demo site, the backend and the frontend.
Make sure Ollama is running first: open the Ollama app, or run `ollama serve`.

**Demo site.** This serves `demo_site/v1` (the baseline) and `demo_site/v2` (the
changed site for maintenance):

```powershell
python -m http.server 8080 --bind 127.0.0.1 --directory demo_site
```

**Backend.** Activate the venv first, and set any model variables from step 2 in
this same terminal:

```powershell
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/docs` to check the API is up. The database is created,
or migrated to the current schema, automatically on startup. Model prompts, usage
and errors are logged in this terminal.

**Frontend:**

```powershell
npm.cmd run dev --prefix frontend -- --port 5173 --strictPort
```

Then open `http://localhost:5173`. Vite forwards API requests to port 8000.

## 4. Walk through the demo

Steps 1–2 work in the UI today. Member 4's Phase 2 screens (code review, runs,
history, maintenance, telemetry) are still being built, so for steps 3–7 use the
same endpoints in Swagger at `http://127.0.0.1:8000/docs` until they land.

1. Inspect `http://127.0.0.1:8080/v1/`, select elements, set a testing goal, and
   click **Analyze selection**. Answer any clarification questions.
2. Review the drafted cases and approve them. This saves an approved, versioned
   **test plan** on a frozen snapshot of the page. The response includes its
   `plan_version_id`.
3. Generate code with `POST /sessions/{id}/code/generate` and that
   `plan_version_id`. The new code version is **pending review**: it includes its
   4-layer validation report and can't be run yet. `POST /executions` returns 409.
4. Approve it with `POST /code/versions/{n}/approve`, then run it with
   `POST /executions`. The run uses the frozen URL and records per-test status and
   browser time.
5. Optionally edit (`/code/versions/{n}/edit`), revise (`/code/revise`) or restore
   (`/artifacts/playwright_code/versions/{n}/restore`). Each change is a new version
   that needs a new approval. Compare versions with `/artifacts/playwright_code/diff`.
6. Rescan with `POST /maintenance/rescan` and the URL `http://127.0.0.1:8080/v2/`.
   Answer any ambiguity questions with `/clarify`, then approve the repair with
   `/decision`. The repaired code is a new **pending** version, so approve it again
   before re-running.
7. `GET /sessions/{id}/usage` shows model latency and tokens per agent, separately
   from browser execution time.

Isolated execution and the maintenance engine are Member 2's components. Until
they are merged, steps 4 (run) and 6 return **503 "not available"**, while
everything else works.

## 5. Test

```powershell
python -m pytest backend -q
```

The tests need no model, browser or network, because the LLM, worker and repair
engine are faked at their boundaries. The 11 tests skipped in
`backend/test_inspections.py` need a live site and browser.
`backend/tests/test_phase2_integration.py` runs the full Phase 2 flow through the
real app and tries every way around the approval gates.

Check the frontend builds:

```powershell
npm.cmd run build --prefix frontend
```

## API overview

Phase 1:

| Method and endpoint | Purpose |
|---|---|
| `POST /sessions`, `GET /sessions/{id}` | Create or reload a session |
| `POST /inspections`, `POST /inspections/{id}/preview` | Inspect a page; scroll the live preview |
| `POST /sessions/{id}/scope` | Save selected elements and the testing goal |
| `POST /sessions/{id}/assistant` | Design, clarify and approve test cases (approval creates the plan version) |
| `GET /sessions/{id}/usage` | Model and execution telemetry |

Phase 2, all under `/sessions/{id}`:

| Area | Endpoints |
|---|---|
| Test suites | `GET /suites` |
| Code | `POST /code/generate`, `/code/revise`, `/code/versions/{n}/edit`, `/code/versions/{n}/approve` |
| Execution | `POST /executions`, `GET /executions`, `GET /executions/{run_id}` |
| Maintenance | `POST /maintenance/rescan`, `GET /maintenance/{report_id}`, `POST /maintenance/{report_id}/clarify`, `POST /maintenance/{report_id}/decision` |
| Versions | `GET /artifacts/{type}/versions[/{n}]`, `GET /artifacts/{type}/diff`, `POST /artifacts/{type}/versions/{n}/restore`, `POST /artifacts/{type}/versions/{n}/approve` |

Request bodies, status codes and the `?suite_id=` rule are in the
[Phase 2 API section](design/phase2-architecture.md#8-phase-2-api).

## Data and secrets

- Sessions, versions, runs and telemetry are saved in
  `storage/web_testing_assistant.db`.
- `*.db` files and `.venv/` are git-ignored. Keep database files and API keys out
  of commits and the submission.
- API keys are read only from environment variables.
