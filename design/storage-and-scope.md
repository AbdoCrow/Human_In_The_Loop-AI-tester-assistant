# Phase 1 architecture, storage, and tester scope

> Phase 2 extends this design with versions, approval gates, execution and
> maintenance: see [phase2-architecture.md](phase2-architecture.md).

The prototype captures a page in visible Chromium and saves the observations and
tester scope in SQLite. The proposed assistant uses that evidence to suggest a
next step or ask for a specific missing detail. Dashed connections in the component
diagram indicate planned integrations.

## 1. Responsibility

- **Storage:** inspection results and tester scope persist in SQLite. The schema
  also supports assistant messages and model usage. The live browser state is held
  in memory, so opening a live view requires a new inspection after restart.
- **Scope:** the tester decides which inspected elements and which testing goal are
  in play. The assistant never widens that scope on its own.

## 2. Components

```mermaid
flowchart LR
    Tester[Human tester] <-->|URL, scope, findings| UI[React web interface]
    UI <-->|HTTP JSON| API[FastAPI routes]
    API <-->|Captures and saved scope| Repo[SessionRepository]
    Repo <--> DB[(SQLite)]
    API <-->|Inspect and capture| Runner[Python Playwright runner]
    Runner <-->|Read the page| Browser[Visible Chromium in its own context]
    Browser --> Site[Instructor website]
    API -.-> Agent[Planned assistant controller]
    Agent -.-> Adapter[Planned model adapter]
    Adapter -.-> Model[Local or free-tier model]
    Model -.-> Adapter
    Agent -.-> Tools[Allowlisted read-only tools]
    Tools -.-> Repo
    Agent -.-> Repo
    API -.-> Worker[Planned execution worker for approved versions]
```

- **Frontend:** sends the selection and goal, and shows saved state after a reload.
- **Routes:** validate input and check that the session owns the inspection.
- **`SessionRepository`** (`backend/app/persistence.py`): the only code that reads or
  writes the database.
- **Runner:** Python code called in the API process. It launches a separate headed
  Chromium process and owns one browser context and inspection tab. It exchanges
  captures with the API. The repository handles storage. Phase 2 should use a
  separate worker for approved test code, with a fresh browser context, no model
  credentials or database access, and a time limit.
- **Planned assistant controller:** loads saved scope, checks any requested tool
  arguments, validates model output, and records the exchange. The adapter handles
  the model call and returns usage. The backend writes the evidence.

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

## 4. Inspection and clarification data flow

```mermaid
sequenceDiagram
    participant T as Tester
    participant F as Frontend
    participant B as Backend
    participant R as Playwright and Chromium
    participant S as SQLite via repository
    participant M as Model via planned adapter
    T->>F: Enters a page URL
    F->>B: POST /sessions and POST /inspections
    B->>R: Validate URL and open headed browser
    R-->>B: Observed elements, verified locators, boxes and screenshot
    B->>S: Commit capture and session state together
    B-->>F: Source URL, timestamp and structured findings
    T->>F: Chooses elements and writes a testing goal
    F->>B: POST /sessions/ID/scope after 500 ms
    B->>S: Load the saved inspection
    alt Unknown inspection or element ID
        B-->>F: Reject the change with 404 or 422
    else Valid scope
        B->>S: Save scope
        B-->>F: Confirm the saved scope
    end
    Note over F,S: GET /sessions/ID reloads the saved capture and scope
    rect rgb(245, 241, 255)
        Note over T,M: Planned assistant flow
        T->>F: Requests analysis
        F->>B: POST /assistant with inspection ID, selected IDs and message
        B->>S: Load and validate the saved evidence and tester scope
        B->>M: Send goal and selected locator records
        opt Model requests more observed evidence
            M-->>B: Read-only tool name and arguments
            B->>S: Read evidence after checking IDs and scope
            B->>M: Return observed facts or missing-evidence status
        end
        M-->>B: Grounded next step or clarification, with cited element IDs
        B->>S: Record validated response and measured model usage
        B-->>F: Show suggestion or clarification question
        opt Expected behavior or inputs need clarification
            F-->>T: Ask for the missing detail
            T->>F: Answers or changes the scope
            Note over F,B: Submit another turn with the tester's answer
        end
    end
```

Rules:

- Scope can only reference elements that the saved inspection observed (the server
  checks this, not only the UI).
- Goal text is trimmed; a blank goal is stored as no goal; selected IDs are
  de-duplicated in the order the tester chose them.
- The frontend saves scope for the inspection it marks live. The server accepts
  scope for an inspection owned by the session. A new inspection starts with empty scope.
- The screenshot preview refresh updates the stored capture only; it does not
  overwrite the tester's scope.

## 5. Approval points and validation

- The tester's selection and goal are explicit decisions; they are saved only through
  the scope endpoint.
- Input is validated before saving (limits: goal 2000 characters, 200 elements).
- Webpage text is stored as data and is never executed or treated as an instruction.
- Observations (stored element details) are kept separate from the tester's
  decisions (scope) and from any model output (messages).

### Planned agent tools and clarification

Start with two read-only operations. `get_selected_elements` returns the saved
records for the tester's chosen IDs. `get_inspection_summary` returns the source
URL, capture time, observation count, and whether a newer inspection exists. Bind
both tools to the validated session and inspection on the server. Return only the
fields needed for the request. Set a per-turn tool call limit and a model timeout.

Use a structured decision with `needs_clarification`, a reply, and cited element
IDs. Validate the reply and references before displaying them. If observed facts
are enough to summarize the controls, give that summary. If a test needs an expected
result, input, precondition, or target the tester has yet to specify, ask one focused
question and wait. For example, “What should appear after submission with an invalid
password?” Ask the tester to widen the selection when additional targets are needed.
A match count describes the page at capture time. Recheck the locator on the target
page before an approved run.

## 6. Model usage

The schema can store model/version, provider, hardware or API setup, token counts,
whether counts are estimates, model response time, and the inspection and elements
used. Response time covers the model call. The assistant route and model adapter
are pending, so the current prototype produces no model call records.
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
- **Evidence versions (planned):** live preview refresh replaces its saved capture.
  Freeze the inspection revision used in each model suggestion, test, and repair
  so later browser changes leave the cited evidence available for review.
- **Versions and results (planned):** tables for test cases, generated code versions
  with text diffs and restore, and execution results with screenshots.

```mermaid
flowchart TD
    A[Saved inspection and tester scope] --> B{Enough evidence for a test?}
    B -->|No| C[Ask for a specific missing detail]
    C -->|Tester answers or adjusts the scope| B
    B -->|Yes| D[Draft cases with cited element IDs]
    D --> E[Tester reviews and edits cases]
    E --> F[Generate Playwright draft]
    F --> V[Validate code and locators]
    V --> G{Tester approves this code version for execution?}
    G -->|Request changes| E
    G -->|Approve| H[Isolated runner executes the approved version]
    H --> I[Store and show results and evidence]
    I -->|Site changes| J[Rescan and compare with the earlier capture]
    J --> K[Propose repair with locator diff and evidence]
    K --> L{Tester approves this repair version?}
    L -->|Reject| M[Keep the saved test version]
    L -->|Approve| N[Apply and save a new version]
    N --> V
```

The backend should bind each approval to the reviewed artifact version and
invalidate it when the artifact changes. Applying a repair and executing the
repaired test require separate decisions. The agent proposes changes and the
backend enforces both gates.

## 8. Limitations and assumptions

- One backend process; if two requests change the same session at once, the last
  write wins.
- Screenshots are stored inside the capture, so the file grows with each inspection.
- Tables are created if missing. *(Phase 2 adds versioned startup migrations; see
  [phase2-architecture.md](phase2-architecture.md#3-data-model-schema-v3).)*
- No user accounts: anyone with a session ID can read that session.
- Sessions are never deleted automatically.
- The Phase 1 demo assumes one tester, one active Chromium tab, and a small
  instructor-supplied site. After choosing a local model or free-tier endpoint,
  record the tested model/version, hardware or endpoint setup, context and rate
  limits, actual token usage, and response time from a grounded call. Keep API
  secrets in environment variables outside the submission.
