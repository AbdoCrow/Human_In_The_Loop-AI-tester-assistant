# Phase 2 architecture: versions, approval gates, execution and maintenance

Phase 1 captured a page, saved the tester's scope and drafted test cases. Phase 2
turns approved cases into Page Object Model (POM) code. It runs approved code in
isolation and keeps the tests working when the site changes. A human approves
every step that matters, and the **server** enforces those approvals, not the UI.

This document covers the final architecture. The Phase 1 design is still valid for
inspection and scope: see [storage-and-scope.md](storage-and-scope.md). For models
and hardware, see [model-and-hardware-limits.md](model-and-hardware-limits.md).

## 1. Principles

1. **Evidence is frozen.** Plans and code are generated from an immutable snapshot
   of the inspection, never from the live browser view the tester may still be
   scrolling.
2. **History is append-only.** Every plan and code change is a new immutable
   version: generation, revision, human edit, restore or repair. Nothing is
   overwritten, and a restore copies an old version forward.
3. **Approval belongs to one exact version.** Approving v1 says nothing about v2.
   Edited, revised, restored and repaired code always starts at `pending_review`.
4. **Gates are enforced in three layers:** the routes, the repository, and SQLite
   triggers. A client that skips the UI, forges request fields, or reuses IDs from
   another session is refused.
5. **Model time and browser time are separate telemetry.** They are never added
   together or averaged together.

## 2. Components and ownership

```mermaid
flowchart LR
    Tester[Human tester] <--> UI["React UI<br/>(Member 4)"]
    UI <-->|HTTP JSON| API["FastAPI routes<br/>routes/*.py (Member 3)"]

    subgraph Backend
        API --> Common["routes/common.py<br/>session locks, error mapping,<br/>single approval gate"]
        Common --> Repo["SessionRepository<br/>persistence.py (Member 3)"]
        Repo <--> DB[("SQLite<br/>schema v3 + triggers")]
        API --> Versioning["versioning.py<br/>canonical text, diff, restore"]
        API --> Planner["Planner workflow<br/>workflow.py (Member 1)"]
        API --> CodeGraph["Coder to Validator graph<br/>agents/code_graph.py (Member 1)"]
        CodeGraph --> Validator["4-layer validator +<br/>assertion auditor (Member 1)"]
        Planner --> Adapter["Model adapter<br/>Ollama / free-tier API"]
        CodeGraph --> Adapter
        API --> Exec["execute_approved_code<br/>execution.py (Member 2)"]
        API --> Repair["repair_service<br/>maintenance/ (Member 2)"]
    end

    API <-->|inspect / rescan| Runner["Playwright runner<br/>runner/main.py"]
    Exec --> Sandbox["Isolated pytest worker<br/>runner/executor.py (Member 2)"]
    Runner --> Site[Website under test]
    Sandbox --> Site
```

- **Routes** validate input and load the session's own versions. They call the
  agents, worker and engine, then store the result as a new version or run.
- **`routes/common.py`** holds the shared pieces:
  - `decide_version`, the only approval entry point;
  - per-session `asyncio.Lock`s, held only around "read head, then write", never
    during a model call;
  - one mapping from repository errors to HTTP status codes.
- **`SessionRepository`** is still the only code that touches SQLite. It re-checks
  every gate inside its write transaction.
- **`versioning.py`** is pure logic: stable canonical text, line-numbered diffs, and
  restore arguments.
- **External boundaries:** the LLM, the Playwright runner, the execution worker and
  the repair engine. These are the only pieces the tests replace with fakes.

## 3. Data model (schema v3)

```mermaid
erDiagram
    sessions ||--o{ inspections : captures
    sessions ||--o{ inspection_snapshots : freezes
    sessions ||--o{ test_suites : groups
    test_suites ||--o{ artifact_versions : "numbers per suite"
    inspection_snapshots ||--o{ artifact_versions : "evidence for"
    artifact_versions ||--o{ artifact_versions : "parent / restored_from"
    artifact_versions ||--o{ execution_runs : "approved code runs"
    execution_runs ||--o{ execution_case_results : "one per test"
    artifact_versions ||--o{ maintenance_reports : "baseline code"
    maintenance_reports }o--|| inspection_snapshots : "baseline + rescan"
    sessions ||--o{ model_calls : "planner / coder usage"
    artifact_versions ||--o{ model_calls : "produced by"
```

| Table | What it stores | Immutability enforced by SQLite |
|---|---|---|
| `inspection_snapshots` | Frozen copy of an inspection plus a SHA-256 of its content. Identical content reuses one snapshot. | No `UPDATE` at all |
| `test_suites` | One suite per *page URL + testing goal* (ignoring case, spacing, trailing `/` and `#fragment`) | No `UPDATE` at all |
| `artifact_versions` | Plans (`test_plan`) and code (`playwright_code`): content, canonical text, validation report, lineage | Only the single `pending_review` → `approved`/`rejected` decision can change. `UNIQUE(session, type, suite, number)` |
| `execution_runs`, `execution_case_results` | One isolated run of an approved code version, with per-case results | Append-only |
| `maintenance_reports` | Rescan comparison, clarifications, the proposed repair and its server-side validation | Frozen once `clean`, `applied` or `rejected`. Identity fields never change |
| `model_calls` | Phase 1 usage, plus `agent_role` and `artifact_version_id` | — |

**Version lineage.** A plan or code version has:
- a `parent_version_id`, the head of its suite when it was created;
- for restores, a `restored_from_version_id`;
- a `source_action`: `ai_generated`, `feedback_revision`, `human_edit`, `restored`
  or `maintenance_repair`.

Code also records the `plan_version_id` it was generated from, so revision, edit
and execution can check against the approved plan's test IDs. Links never cross
sessions or suites; the repository refuses such a link as "not found".

**Test suites.** Different goals on the same site get separate lineages. Version
numbers, heads, diffs and restores never cross suites. Routes that take a
version number accept `?suite_id=`:
- left out, the session's only suite is used;
- with several suites, the server returns **422** instead of guessing.

**Migrations** run on startup and are idempotent:
- **Phase 1 → v2:** adds `agent_role` and `artifact_version_id` to `model_calls`
  using `PRAGMA table_info`.
- **v2 → v3:** rebuilds `artifact_versions` with `suite_id`, following SQLite's
  documented rebuild procedure in one transaction:
  1. foreign keys off;
  2. create the new table and copy every row into a default suite per session;
  3. drop the old table, rename the new one, recreate the trigger;
  4. run `PRAGMA foreign_key_check`.

  Any failure rolls back the whole rebuild. `PRAGMA user_version` is stamped only
  after success.

## 4. Version lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending_review: generate / revise / edit / restore / repair
    [*] --> approved: test plan from approve_cases (the tester's approval)
    pending_review --> approved: approve (code needs validation.passed)
    pending_review --> rejected: reject
    approved --> [*]
    rejected --> [*]
    note right of approved
        Final: a new change creates a new version,
        which starts at pending_review again.
    end note
```

- A **test plan** is created `approved` at the moment the tester approves the cases.
  That approval *is* the plan's approval. A restored plan is `pending_review` and is
  approved with `POST /artifacts/test_plan/versions/{n}/approve`.
- A **code version** is always created `pending_review`. It can only be approved if
  the server's own validation report passed.
- **Restore** never changes history. It copies the content, snapshot and validation
  of an old version into a new head that needs a fresh approval. Restoring the
  current head returns 409.

## 5. Approval gates

| Gate | Where it is enforced | Refusal | Proven by |
|---|---|---|---|
| Code is generated only from an **approved plan** of the same session | `routes/code.py` | 409 / 404 | `test_code_api.py` |
| New and changed code starts **pending** (generate, revise, edit, restore, repair) | repository + SQLite trigger | — | `test_phase2_versions_storage.py`, `test_phase2_integration.py` |
| Only code whose **server-side validation passed** can be approved | `decide_artifact_version` | 409 | `test_phase2_integration.py::test_both_approve_routes_share_one_gate` |
| A version is **decided once**; a rejected version cannot be re-approved | repository + trigger | 409 | `test_versions_api.py`, `test_phase2_storage.py` |
| Only **approved, validated** code is executed, and the worker is never started otherwise | `routes/executions.py` + `save_execution_run` | 409 | `test_executions_api.py`, `test_phase2_integration.py` |
| Execution always targets the **URL frozen** in the version's snapshot | `routes/executions.py` | — | `test_executions_api.py` |
| Approving a **repair** creates a *pending* version; a **rerun** needs a second, separate approval | `routes/maintenance.py` | 409 on run | `test_maintenance_api.py`, `test_phase2_integration.py` |
| Repairs are **re-validated by the server** (strict assertions); the engine's own verdict is ignored | `routes/maintenance.py` | 409 | `test_maintenance_api.py` |
| A maintenance decision is made **once** | compare-and-set update + trigger | 409 | `test_maintenance_api.py` |
| IDs from **another session** (plan, version, run, report, suite) are never accepted | every lookup is scoped to the session | 404 | `test_phase2_integration.py::test_ids_from_another_session_are_never_accepted` |
| **Forged** `approval_status` or `validation` fields in request bodies are ignored | request schemas carry no such fields | — | `test_phase2_integration.py` |
| No hidden route can change a version; `PUT`, `PATCH` and `DELETE` don't exist | pinned route inventory | 405 | `test_phase2_integration.py::test_route_inventory_has_no_hidden_mutation_paths` |

## 6. Main flows

### 6.1 Plan → code → approval → run

```mermaid
sequenceDiagram
    actor T as Tester
    participant API as FastAPI
    participant R as Repository
    participant C as Coder graph
    participant W as Execution worker
    T->>API: approve_cases (assistant)
    API->>R: freeze snapshot, get or create suite
    API->>R: test_plan vN (approved)
    T->>API: POST /code/generate {plan_version_id}
    API->>R: plan approved and in this session?
    API->>C: frozen elements + plan (up to 3 attempts)
    C-->>API: code + validation report
    API->>R: playwright_code vM (pending_review), link coder calls
    T->>API: POST /executions {code_version_id}
    API-->>T: 409 (not approved), worker never started
    T->>API: POST /code/versions/M/approve
    API->>R: decide once (needs validation.passed)
    T->>API: POST /executions {code_version_id}
    API->>W: approved code + frozen target URL
    W-->>API: run with per-case results and timing
    API->>R: save run (re-checks approval)
```

### 6.2 Site change → rescan → repair → separate rerun approval

```mermaid
sequenceDiagram
    actor T as Tester
    participant API as FastAPI
    participant R as Repository
    participant E as Repair engine
    T->>API: POST /maintenance/rescan {code_version_id, url}
    API->>API: capture page as a new inspection (tester scope untouched)
    API->>R: freeze rescan snapshot
    API->>E: baseline vs rescan elements
    E-->>API: report (clean / clarification_required / proposal_ready)
    opt ambiguous element
        T->>API: POST /maintenance/{id}/clarify {selections}
    end
    API->>API: re-validate the proposed code strictly + compute the diff
    T->>API: POST /maintenance/{id}/decision {approve_repair}
    API->>R: maintenance_repair version (pending_review) on the rescan snapshot
    T->>API: POST /code/versions/K/approve
    T->>API: POST /executions (runs against the rescanned URL)
```

## 7. Telemetry

`GET /sessions/{id}/usage` returns two separate groups of fields. No number in one
is ever computed from the other:

- **Model telemetry** (`model_calls`):
  - `summary`: call counts, reused calls, tokens, average latency and average tokens.
  - `summary_by_agent_role`: the same summary per `planner` and `coder`. Phase 1
    calls appear as `unassigned`.
  - `calls[]`: each call with its `agent_role` and the `artifact_version_id` it
    produced. Every coder attempt is recorded, retries included.
- **Execution telemetry** (`execution_runs`):
  - `execution.run_count`, and counts per outcome: `passed`, `failed`, `error`,
    `timeout`.
  - Total case count, and total, average and maximum `execution_duration_ms`.

`?inspection_id=` filters both groups. For execution it uses the inspection of
each run's code version. Per-run detail is in `GET /sessions/{id}/executions`.

## 8. Phase 2 API

Every path is under `/sessions/{session_id}`. A `?suite_id=` is needed only once the
session has several test suites.

| Method and path | Body | Returns |
|---|---|---|
| `GET /suites` | — | Test suites with their latest plan and code version numbers |
| `POST /code/generate` | `plan_version_id` | New code version (`pending_review`) with its validation report |
| `POST /code/revise` | `code_version_id`, `feedback`, optional `execution_run_id` (a run of that version) | New revised code version |
| `POST /code/versions/{n}/edit` | `page_object_code`, `test_spec_code`, optional `element_bindings` | New `human_edit` version. Assertion weakening shows up as warnings |
| `POST /code/versions/{n}/approve` | `decision` (`approve`/`reject`), optional `note` | The decided version |
| `POST /executions` | `code_version_id`, optional `test_ids` (subset of the plan's IDs) | Run with per-case results |
| `GET /executions`, `GET /executions/{run_id}` | — | Run history, or one run in full |
| `POST /maintenance/rescan` | `code_version_id`, optional `url` | Maintenance report |
| `GET /maintenance/{report_id}` | — | Maintenance report |
| `POST /maintenance/{report_id}/clarify` | `selections[]`: `baseline_element_id` plus a candidate or `guidance` | Updated report |
| `POST /maintenance/{report_id}/decision` | `decision` (`approve_repair`/`reject_repair`), optional `note` | Final report. On approval it includes `applied_code_version_id` |
| `GET /artifacts/{type}/versions` | — | Versions, newest first (`type` = `test_plan` or `playwright_code`) |
| `GET /artifacts/{type}/versions/{n}` | — | One version with content, canonical text and validation |
| `GET /artifacts/{type}/diff` | query: `from_version`, `to_version`, optional `context` (0–500) or `full=true` | Unified diff plus line-numbered `lines[]` |
| `POST /artifacts/{type}/versions/{n}/restore` | — | New head (`pending_review`) copied from version `n` |
| `POST /artifacts/{type}/versions/{n}/approve` | `decision`, optional `note` | The decided version (same gate as the code approve route) |
| `GET /usage` | query: optional `inspection_id` | Model telemetry and execution telemetry (section 7) |

**Error contract**

| Status | Meaning |
|---|---|
| 404 | Not found *in this session*: session, version, run, report, snapshot or suite |
| 409 | An approval gate refused the request, or there is a conflict (already decided, restoring the head, a no-op edit) |
| 422 | Invalid input, unknown `test_ids`, or an ambiguous version number without `suite_id` |
| 502 | The model or the worker/engine returned unusable output, or a result for another session or version |
| 503 | The model server is unreachable, or a Member 2 component is not implemented yet |

## 9. Testing strategy

- **Repository and schema:** temporary SQLite files. These cover immutability
  triggers, version numbering, the migrations (including a rebuilt v2 file and a
  deliberately failed rebuild) and session scoping.
- **Routes:** FastAPI `TestClient` over small apps. Only the LLM, worker, engine and
  runner are faked. The real LangGraph graph, the 4-layer validator and the
  assertion auditor all run.
- **End to end:** `backend/tests/test_phase2_integration.py` drives the real
  `backend.app.main` app. It goes inspect → scope → design → approve plan →
  generate → edit → restore → rescan → repair, and tries every bypass on the way.
- Run everything with `python -m pytest backend -q`. The 11 tests skipped in
  `backend/test_inspections.py` need a live site and browser.

## 10. Known limitations

- **Member 2's components are still stubs:** `execution.py`, `runner/executor.py`,
  `maintenance/diff_engine.py` and `maintenance/repair_service.py`.
  - Until they land, execution and maintenance routes return **503**.
  - The routes, gates and storage are finished and tested against fakes that follow
    the stub contracts.
- **Maintenance model calls are not recorded yet.** The repair-service functions
  take no `save_usage` callback, so any model calls they make are missing from
  `/usage`.
- **Planner calls show as `unassigned`** until `workflow.py`'s `usage_saver`
  passes `agent_role="planner"` (Member 1's file).
- **One backend process.** Locks are in-process, so running several workers would
  need database-level locking.
- **No user accounts.** Anyone with a session ID can use that session.
- **Database growth.** Snapshots and screenshots are stored inline, so the database
  grows with each inspection and rescan. Nothing is deleted automatically.
