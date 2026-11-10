# Human-in-the-Loop Web Testing Assistant

## API Catalog

the api cat
| Method and endpoint | Frontend sends | Backend returns |
|---|---|---|
| `POST /sessions` | Nothing | `session_id` |
| `POST /inspections` | `session_id`, `url` | `inspection_id`, `url`, `inspected_at`, `elements` |
| `GET /sessions/{session_id}` | Session ID in the URL | Saved inspections, selected elements, testing goal, and assistant messages |
| `POST /assistant` | `session_id`, `inspection_id`, `selected_element_ids`, `message` | `reply`, `needs_clarification`, `model`, `total_tokens`, `tokens_estimated`, `response_time_ms` |

- `frontend/`: React, TypeScript, and Vite; app entry, inspection page, components, API client, types, and stylesheet.
- `backend/`: Python and FastAPI; app configuration, routes, schemas, and inspection coordination.
- `backend/app/model_adapter.py`: replaceable integration for a local model or free-tier API.
- `backend/app/persistence.py`: persistence reserved for later implementation.
- `runner/`: separate Python Playwright runner, page inspection, and locator validation.
- `storage/`: reserved for future SQLite storage; no database is created.
- `phase2/`: empty directories for test generation, execution, and maintenance.
- `.env.example`: configuration names with empty values.
