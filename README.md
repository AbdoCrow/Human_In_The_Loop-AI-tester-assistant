# Human-in-the-Loop Web Testing Assistant

## API Catalog

| Method and endpoint | Frontend sends | Backend returns |
|---|---|---|
| `POST /sessions` | Nothing | `session_id` |
| `POST /inspections` | `session_id`, `url` | Inspection ID, source URL, timestamp, elements, and screenshot preview |
| `POST /inspections/{inspection_id}/preview` | `session_id` and optional scroll deltas | Updated capture of the open Chromium view |
| `GET /sessions/{session_id}` | Session ID in the URL | Saved inspections, selected elements, testing goal, and assistant messages |
| `POST /sessions/{session_id}/scope` | `inspection_id`, selected element IDs, and testing goal | Validated saved scope |
| `GET /sessions/{session_id}/usage` | Optional `inspection_id` query parameter | Model call records and summary, currently empty |

The frontend is prepared to call `POST /assistant`. That route and the model
adapter are pending. See the [Phase 1 design](design/storage-and-scope.md) for the
component diagram, data flow, and approval gates.

## Run the inspection prototype

From the project root, install the Python dependencies and Chromium, then start
FastAPI. Run it in a desktop session so the headed browser can open.

```powershell
python -m pip install -r backend/requirements.txt
python -m playwright install chromium
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

In a second terminal, from the project root, start the frontend.

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev -- --port 5173 --strictPort
```

Open `http://localhost:5173`, inspect a supplied page, select elements, and enter
a goal. Vite forwards API requests to port 8000. The backend creates its SQLite
file at `storage/web_testing_assistant.db`. To use another location, set
`DATABASE_PATH` in the backend terminal before starting it. Keep database files
and API secrets out of the submission.
