# Storage and tester scope: design

This section describes how the assistant remembers what it observed and what the
tester decided is in scope. Items marked **planned** are not implemented yet.

## 1. Responsibility

- **Storage:** inspection results, the tester's scope, assistant messages and model
  usage are saved in a local SQLite database, so later steps refer to what the
  assistant actually observed, and a restart loses nothing.
- **Scope:** the tester decides which inspected elements and which testing goal are
  in play. The assistant never widens that scope on its own.

## 2. Components

```mermaid
flowchart LR
    UI[Frontend] -->|HTTP JSON| API[FastAPI routes]
    API --> Repo[SessionRepository]
    Repo --> DB[(SQLite file)]
    API -->|inspect page| Runner[Playwright runner]
    Model[Model adapter] -->|add_model_call| Repo
```

- **Frontend:** sends the selection and goal, and shows saved state after a reload.
- **Routes:** validate input and turn storage errors into HTTP responses.
- **`SessionRepository`** (`backend/app/persistence.py`): the only code that reads or
  writes the database.
- **Runner:** a separate process that opens the visible browser. It never touches the
  database; the backend saves what the runner returns.
- **Model adapter:** reports usage through `add_model_call`; it does not own storage.

## 3. Database

One SQLite file, by default `storage/web_testing_assistant.db`. Set `DATABASE_PATH`
to change it. Relative paths are resolved from the project root. The file and its
tables are created automatically on startup, and the file is ignored by git.

| Table | One row per | Main columns |
|---|---|---|
| `sessions` | tester session | `session_id`, `created_at`, `active_inspection_id`, `testing_goal`, `selected_element_ids` (JSON list) |
| `inspections` | page capture | `seq` (order), `inspection_id`, `session_id`, `url`, `inspected_at`, `data` (JSON: elements and preview) |
| `assistant_messages` | message | `message_id`, `session_id`, `created_at`, `data` (JSON) |
| `model_calls` | model call | `call_id`, `session_id`, `inspection_id`, `element_ids`, `purpose`, `model`, `provider`, `setup`, token columns, `tokens_estimated`, `response_time_ms`, `reused` |

Design choices:

- **SQLite:** needs no server, is part of Python, and one file is easy to submit and reset.
- **Captures stored as JSON:** the runner may add element fields over time, and
  keeping the complete capture means later steps see exactly what was observed.
  `url` and `inspected_at` are separate columns so rescans can find captures by page.
- **Deleting a session** deletes its inspections, messages and model calls.
- **Concurrency:** one shared connection guarded by a lock, with a transaction around
  each operation. This is enough for a single backend process.

## 4. Scope data flow

```mermaid
sequenceDiagram
    participant T as Tester
    participant F as Frontend
    participant B as Backend
    participant S as SQLite
    T->>F: selects elements and types a goal
    F->>F: wait 500 ms for further changes
    F->>B: POST /sessions/ID/scope
    B->>S: load session
    B->>B: check inspection and element IDs were observed
    alt unknown inspection or element
        B-->>F: 404 or 422, nothing saved
    else valid
        B->>S: save scope
        B-->>F: stored scope
    end
    Note over F,S: After a reload, GET /sessions/ID restores inspection, selection and goal
```

Rules:

- Scope can only reference elements that the saved inspection observed (the server
  checks this, not only the UI).
- Goal text is trimmed; a blank goal is stored as no goal; selected IDs are
  de-duplicated in the order the tester chose them.
- Scope belongs to the inspection currently open in the runner. A new inspection
  starts with an empty scope.
- The screenshot preview refresh updates the stored capture only; it does not
  overwrite the tester's scope.

## 5. Approval points and validation

- The tester's selection and goal are explicit decisions; they are saved only through
  the scope endpoint.
- Input is validated before saving (limits: goal 2000 characters, 200 elements).
- Webpage text is stored as data and is never executed or treated as an instruction.
- Observations (stored element details) are kept separate from the tester's
  decisions (scope) and from any model output (messages).

## 6. Model usage

Each model call is saved with the model name, provider, hardware or API setup, token
counts, whether the counts are estimates, response time, and which inspection and
elements it used. Response time covers the model only, never browser or test time.
`GET /sessions/{id}/usage` returns the calls and a summary for the session or, with
`?inspection_id=`, for one page. Reused answers are marked and excluded from token
totals and average response time, so they are not mistaken for fresh calls.

## 7. How later phases use stored data

- **Test design:** cases are suggested from the stored elements and the saved scope
  and goal, and cite element IDs.
- **Code generation and locator checks:** locators in generated code are compared
  with the stored elements, including their match counts, before execution.
- **Rescan and repair:** a requested rescan is stored as a new inspection of the same
  URL; comparing it with the earlier one shows changed locators with evidence.
- **Versions and results (planned):** tables for test cases, generated code versions
  with text diffs and restore, and execution results with screenshots.

## 8. Limitations and assumptions

- One backend process; if two requests change the same session at once, the last
  write wins.
- Screenshots are stored inside the capture, so the file grows with each inspection.
- Tables are created if missing, but there are no migrations yet.
- No user accounts: anyone with a session ID can read that session.
- Sessions are never deleted automatically.