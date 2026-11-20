# Human-in-the-Loop Web Testing Assistant

## API Catalog

| Method and endpoint | Frontend sends | Backend returns |
|---|---|---|
| `POST /sessions` | Nothing | `session_id` |
| `POST /inspections` | `session_id`, `url` | Inspection ID, source URL, timestamp, elements, and screenshot preview |
| `POST /inspections/{inspection_id}/preview` | `session_id` and optional scroll deltas | Updated capture of the open Chromium view |
| `GET /sessions/{session_id}` | Session ID in the URL | Saved inspections, selected elements, testing goal, and assistant messages |
| `POST /sessions/{session_id}/scope` | `inspection_id`, selected element IDs, and testing goal | Validated saved scope |
| `GET /sessions/{session_id}/usage` | Optional `inspection_id` query parameter | Model call records and usage summary |

The assistant uses `POST /sessions/{session_id}/assistant` for test-case drafting
and review. See the [Phase 1 design](design/storage-and-scope.md) for the component
diagram, data flow, and approval gates.

## Run Phase 1 locally

Install Python, Node.js with npm, and Ollama. Run the following commands in
PowerShell on a desktop session so Playwright can open its Chromium window.

### 1. Start Ollama

Open the Ollama app or run `ollama serve` in a dedicated terminal if the server is
stopped. In another terminal, download and verify the test-case model.

```powershell
ollama pull deepseek-r1:8b
ollama list
```

### 2. Start the backend

From the project root, install the Python dependencies and Chromium on first
setup. Set the model in the same terminal where you start FastAPI.

```powershell
python -m pip install -r backend/requirements.txt
python -m playwright install chromium
$env:TEST_CASE_MODEL = "deepseek-r1:8b"
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/docs` to verify the API is running. FastAPI starts
Playwright when you inspect a page. Model prompts, responses, and token usage
appear in the backend terminal. If a previous backend process is using port
`8000`, stop it with `Ctrl+C` in its terminal before restarting it.

### 3. Start the frontend

Open a separate PowerShell terminal at the project root. Run `npm.cmd ci` on
first setup or after the lockfile changes.

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev -- --port 5173 --strictPort
```

### 4. Try Phase 1

1. Open `http://localhost:5173` and inspect a test page.
2. Select the relevant elements, click **Set testing goal**, and describe what
   the test should verify.
3. Click **Analyze selection** and answer any clarification questions.
4. Review or edit the draft cases, then approve the selected cases. Use
   **Export Markdown** to download the cases.

Vite forwards API requests to port `8000`. The backend saves sessions,
inspections, and reviews in `storage/web_testing_assistant.db`. Set
`DATABASE_PATH` in the backend terminal before startup to use another SQLite
file. Keep database files and API secrets out of the submission.
