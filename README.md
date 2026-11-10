# Human-in-the-Loop Web Testing Assistant

This repository contains only an empty project skeleton.

- `frontend/`: React, TypeScript, and Vite; app entry, inspection page, components, API client, types, and stylesheet.
- `backend/`: Python and FastAPI; app configuration, routes, schemas, and inspection coordination.
- `backend/app/model_adapter.py`: replaceable integration for a local model or free-tier API.
- `backend/app/persistence.py`: persistence reserved for later implementation.
- `runner/`: separate Python Playwright runner, page inspection, and locator validation.
- `storage/`: reserved for future SQLite storage; no database is created.
- `phase2/`: empty directories for test generation, execution, and maintenance.
- `.env.example`: configuration names with empty values.
