# PR #6 Full-Stack End-to-End Test & Security/Quality Audit Report

**Branch / PR Reviewed:** PR #6 (`feat/frontend-e2e`, commit `bda48aa`, integrating Member 1 `f865368`, Member 2 `browser-runner`, Member 3 `storage-phase2`, and Member 4 `feat/frontend-e2e`)  
**Live Model Tested:** Qwen Cloud (`qwen4-35b-a3b`, free-tier Model Studio)  
**Test Environment:** Windows 11, Python 3.14.3, Playwright Chromium, FastAPI + SQLite (`e2e_pr6.db`), React 19 + Vite 7  
**Recorded Media Produced:** **11 full `.webm` videos** + **53 full-page `.png` screenshots** (all linked and embedded below)

---

## 1. Executive Verdict: **FIX BEFORE MERGE** (3 Critical Demo-Day Blockers Found Live)

| Category | Score | Summary |
| :--- | :---: | :--- |
| **Rubric Alignment & Architecture** | **8.5 / 10** | Strong end-to-end Phase 2 architecture: immutable SQLite versioning + triggers, multi-suite isolation, 5-signal locator diff + ambiguity margin gate, dual approval gates, Assertion Integrity Auditor, and clean React UI. Blocked from 10/10 by `v1 -> v2` repair URL bug (C3), missing `role="status"` discovery preventing `?bug=1` detection (H1), missing maintenance telemetry (H2), and stripped `evidence_summary` (H3). |
| **Security & Sandbox Isolation** | **8.0 / 10** | Layer 2 AST validator (15/15 adversarial payloads blocked), Assertion Integrity Auditor (19/19 cheats blocked), provider allowlist & secret redaction, SQLite approval triggers, and `context.route` same-origin enforcement all passed live penetration checks. Minor hardening needed for `ws://`/`file://` scheme filtering and disabling third-party pytest plugins in the sandbox (M3). |
| **Runner & Cross-Platform Reliability** | **4.5 / 10** | **Two critical Windows blockers** break real execution out of the box: `python -I -m pytest` fails 100% on user-site-packages Python (`No module named pytest`, C1), and **every real failing Playwright `expect()` assertion crashes `POST /executions` with HTTP 500** due to a `UnicodeDecodeError` on `×` (`0xd7`) in subprocess stdout (C2). |
| **Live End-to-End & UI Polish** | **7.5 / 10** | Once run inside a venv, passing runs, screenshot zoom, subset runs, live LangGraph self-correction, adversarial revision refusal, multi-suite catalog filtering, side-by-side diffs, non-destructive restore, and a real external university portal (`https://stds.eng.cu.edu.eg/`, 3/3 passed) all worked live. 4 UI clipping/layout defects need polish (L1–L4). |

> [!CAUTION]
> **Three Critical bugs will break a live Week 13 demo if merged as-is:**
> 1. **C1 (`runner/executor.py:185`)**: Running the backend with default host Python (no `.venv`) causes **100% of test executions** to crash with `No module named pytest`.
> 2. **C2 (`runner/executor.py:203-210`)**: On Windows, **every real failing Playwright `expect(...)` assertion** crashes `POST /sessions/{id}/executions` with **HTTP 500** (`UnicodeDecodeError` on Playwright's `×` character `0xd7` leaving `stdout=None`).
> 3. **C3 (`backend/app/maintenance/repair_service.py:64`)**: Maintenance repair passes `target_url=""`, so repaired `test_spec_code` keeps `LOGIN_URL = ".../v1/index.html"`. Rerunning the repaired test on `demo_site/v2` opens **v1** with **v2** locators and **fails 0/2**!

---

## 2. Recorded End-to-End Test Matrix (Videos & Screenshots)

Every test below was executed live through the real React UI (`http://127.0.0.1:5173`), real FastAPI backend (`http://127.0.0.1:8000`), real SQLite database, real visible Chromium runner, and live Qwen (`qwen4-35b-a3b`) LLM.

| # | Test Scenario (Non-Trivial Pass / Audit Check) | Outcome | Video Recording | Key Screenshots |
| :---: | :--- | :---: | :--- | :--- |
| **1** | **UI Inspection + Element Selection + Reload Storage Persistence** (`demo_site/v1`, 7 elements observed, reload restores selection from SQLite; confirms `role="status"` missing) | **PASS** *(H1 noted)* | [test01_inspect_and_storage.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/videos/test01_inspect_and_storage.webm) | `01`–`04` |
| **2** | **Ambiguous Goal → Clarification → Non-Trivial Design → Human Edit → Approval Gate 1** (confirms `source_action="human_edit"`, catches stripped `evidence_summary` H3) | **PASS** *(H3 caught)* | [test02_planner_clarify_edit_approve.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/videos/test02_planner_clarify_edit_approve.webm) | `05`–`09` |
| **3** | **POM Code Gen → 4-Layer Validation → Unapproved HTTP 409 Gate → Manual Edit v2 → Diff → Approve Gate 2** | **PASS** | [test03_codegen_edit_and_gates.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/videos/test03_codegen_edit_and_gates.webm) | `10`–`15` |
| **4A** | **Isolated Runner on Default Host Python** (reproduces Critical Bug C1: `python -I -m pytest` → `No module named pytest`) | **FAIL (C1)** | [test04a_host_python_runner_bug.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/videos/test04a_host_python_runner_bug.webm) | `16`–`17` |
| **4B** | **Backend Restart Persistence + Visible Chromium Execution (2/2 PASS) + Screenshot Zoom + Subset Run (1/1 PASS)** | **PASS** | [test04b_runner_visible_pass_and_zoom.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/videos/test04b_runner_visible_pass_and_zoom.webm) | `18`–`20` |
| **5** | **Adversarial Assertion-Weakening Refusal (v3) + Failing `expect()` HTTP 500 Repro (v4, C2) + Failure Card/Traceback (v5) + Feedback Revision → Rerun PASS (v6)** | **FAIL on v4 (C2)** / **PASS on v3,v5,v6** | [test05_failure_500_bug_and_revise_loop.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/videos/test05_failure_500_bug_and_revise_loop.webm) | `21`–`28` |
| **6** | **Assisted Maintenance `v1 → v2`** (Clear Email drift 94% + Ambiguous Sign In split 76% vs 66% + AI Clarification + Candidate choice + Minimal Repair Diff + Dual Approval Gates `409` → **Rerun fails 0/2 due to C3!**) | **FAIL on Rerun (C3)** | [test06_maintenance_v1_to_v2.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/videos/test06_maintenance_v1_to_v2.webm) | `29`–`35` |
| **7** | **Multi-Suite Isolation (Suite 2 Catalog Filter: 4/4 PASS) + History Side-by-Side Diff + Non-Destructive Restore v1 + Telemetry & SQLite Audit** | **PASS** *(H2, H4 caught)* | [test07_multisite_history_restore_telemetry.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/videos/test07_multisite_history_restore_telemetry.webm) | `36`–`43` |
| **8A** | **Live Sandbox Origin-Allowlist Penetration Test** (`fetch()` to evil origin blocked; `evil_hits=[]`, `blocked_origins=['http://127.0.0.1:...']`) | **PASS** *(M3 noted)* | *(CLI subprocess check)* | — |
| **8B** | **External Site 1 — `https://stds.eng.cu.edu.eg/` Inspection & Locator Audit** (6/6 verified, 3/6 brittle `#ext-gen*` IDs despite semantic `role` candidates) | **PASS** *(M1, L2 caught)* | [test_08b_stds_eng_cu_edu_eg.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/videos/test_08b_stds_eng_cu_edu_eg.webm) | `44_*` |
| **8C** | **External Site 2 — `https://github.com/AbdoCrow/GENAI-AI-tester-assistant/pull/6`** (private repo returns HTTP 404; cleanly surfaced as UI error alert) | **EXPECTED 404** | [test_08c_github_pr6_page.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/videos/test_08c_github_pr6_page.webm) | `45_*` |
| **8D** | **External Site 1 FULL E2E Pipeline (`https://stds.eng.cu.edu.eg/`)** (Inspect → Plan → Coder LangGraph self-correction retry → Approve → **3/3 PASS in visible Chromium!**) | **PASS (3/3)** | [test_08d_stds_full_e2e_pipeline.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/videos/test_08d_stds_full_e2e_pipeline.webm) | `46`–`49` |

*(Note: Your message pasted the PR #6 GitHub link twice where you asked to test a target website at the end. To be thorough, we tested both the PR #6 URL—which returns 404 unauthenticated because the repository is private—and the real public university portal `https://stds.eng.cu.edu.eg/` you tested earlier, end-to-end through execution.)*

---

## 3. Visual Walkthrough (Embedded Evidence Screenshots)

### Critical Failures Caught Live

````carousel
![C1: Host Python -I runner crash (No module named pytest)](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots/17_runs_host_python_I_bug_reproduced.png)
<!-- slide -->
![C2: Real failing Playwright expect() crashes POST /executions with HTTP 500](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots/23_runs_v4_playwright_expect_failure_500_bug.png)
<!-- slide -->
![C3: Repaired v7 still opens Demo Portal (v1) with v2 locators and fails 0/2](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots/35_runs_repaired_version_passed_on_v2.png)
````

### Working End-to-End Flows & Visual UI Findings

````carousel
![Inspect demo_site/v1 with interactive overlays (note: status banners absent)](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots/02_v1_inspected_elements_and_preview.png)
<!-- slide -->
![Code Review v1: all 4 validation layers pass (note: Status badge clipped in right column)](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots/11_code_generated_v1_pom_and_validation.png)
<!-- slide -->
![Visible browser execution: 2/2 passed with per-case screenshots and separate timing](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots/18_runs_v2_visible_browser_all_passed.png)
<!-- slide -->
![Screenshot Zoom modal showing live Demo Portal v1 welcome message](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots/19_runs_screenshot_zoom_modal.png)
<!-- slide -->
![Real failure card (v5 ASCII assert) with traceback, screenshot, and Send Feedback](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots/24_runs_v5_failure_card_traceback_and_screenshot.png)
<!-- slide -->
![Assisted Maintenance v1->v2: 5-signal similarity bars + Ambiguity Resolver cards](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots/30_maintenance_v2_diff_and_ambiguity_resolver.png)
<!-- slide -->
![Proposed minimal locator repair diff (+6/-6) with strict validation checklist](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots/32_maintenance_proposed_repair_diff_and_validation.png)
<!-- slide -->
![Multi-suite Suite 2 (Catalog Filter): 4/4 passed in visible Chromium](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots/38_suite2_catalog_visible_browser_passed.png)
<!-- slide -->
![History Side-by-Side Diff + Telemetry (note AGENT: UNASSIGNED & missing maintenance calls)](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots/40_history_side_by_side_diff.png)
<!-- slide -->
![External site stds.eng.cu.edu.eg: #ext-gen32 picked over role candidate + tall raw JSON](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots/44_stds_03_elements_selected_with_locator_details.png)
<!-- slide -->
![External site stds.eng.cu.edu.eg: full E2E 3/3 passed in visible Chromium (5.19 s)](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots/49_stds_full_04_visible_browser_run_result.png)
````

---

## 4. Findings Ranked by Severity

### Critical Findings

#### C1. `python -I -m pytest` Fails 100% of Executions Outside a Virtualenv (`No module named pytest`)
- **Location:** [runner/executor.py](file:///e:/KOLYA/genai/Project/runner/executor.py#L183-L193)
- **Reproduction:** Launch backend with default Windows system Python (`C:\Python314\python.exe`, where `pip install` places `pytest`/`playwright` in `%APPDATA%\Python\Python314\site-packages`), approve any code version, click **Run Approved Tests (Visible Browser)**.
- **Observed Result:** Run fails in 50 ms with `status="error"`, `0/0 passed`, `stderr="C:\\Python314\\python.exe: No module named pytest\n"` (see screenshot `17` and [test04a_host_python_runner_bug.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/videos/test04a_host_python_runner_bug.webm)).
- **Why It Happens:** Python's `-I` flag implies `-s` (disable user site-packages) in addition to `-E` (ignore `PYTHON*` env vars) and `-P` (do not prepend CWD).
- **Minimal Fix:** Replace `"-I"` with `"-E", "-P"` (still blocks `PYTHONPATH` injection and excludes CWD from `sys.path`, while permitting user site-packages where `pytest` and `playwright` are installed).

#### C2. Every Failing Playwright `expect(...)` Assertion Crashes `POST /executions` With HTTP 500 on Windows
- **Location:** [runner/executor.py](file:///e:/KOLYA/genai/Project/runner/executor.py#L203-L212) and [backend/app/execution.py](file:///e:/KOLYA/genai/Project/backend/app/execution.py#L119-L120)
- **Reproduction:** Approve any test whose Playwright `expect(locator).to_have_value(...)` fails (e.g., `v4` in Test 5A) and run it on Windows.
- **Observed Result:** Playwright formats retry call logs with Unicode `×` (`U+00D7`, e.g., `2 × locator resolved to ...`). Because `-I` strips UTF-8 mode, the child process emits cp1252 byte `0xd7`, while the parent's `subprocess.run(..., text=True)` decodes strict UTF-8. `_readerthread` crashes with:
  ```text
  UnicodeDecodeError: 'utf-8' codec can't decode byte 0xd7 in position 1409: invalid continuation byte
  pydantic_core._pydantic_core.ValidationError: 1 validation error for ExecutionRunDetail
  stdout: Input should be a valid string [type=string_type, input_value=None]
  ```
  The API returns **HTTP 500 Internal Server Error**, the run is **not saved**, and the user only sees `API request failed (500).` (screenshot `23`).
- **Minimal Fix:**
  1. In `runner/executor.py:203-210`, pass `encoding="utf-8", errors="replace"` (or capture raw bytes `text=False` and decode with `.decode("utf-8", errors="replace")`), and set `env["PYTHONUTF8"] = "1"` / `env["PYTHONIOENCODING"] = "utf-8"` (effective once `-I` → `-E -P`).
  2. In `backend/app/execution.py:119-120`, guard defensively: `stdout=output.stdout or ""`, `stderr=output.stderr or ""`.

#### C3. Maintenance Repair Passes `target_url=""`, So Repaired `v2` Tests Still Open `v1/index.html` and Fail `0/2`
- **Location:** [backend/app/maintenance/repair_service.py](file:///e:/KOLYA/genai/Project/backend/app/maintenance/repair_service.py#L45-L69), [backend/app/routes/maintenance.py](file:///e:/KOLYA/genai/Project/backend/app/routes/maintenance.py#L214-L223), [backend/app/routes/maintenance.py](file:///e:/KOLYA/genai/Project/backend/app/routes/maintenance.py#L284-L289)
- **Reproduction:** Run full Maintenance flow from `demo_site/v1/index.html` → rescan `demo_site/v2/index.html` → resolve ambiguous Sign In → Approve & Apply Repair → Approve repaired code version (`v7`) → click **Run Approved Tests (Visible Browser)**.
- **Observed Result:** `v7`'s POM correctly updates `#email-input` → `#account-email` and `#submit-btn` → `#member-signin-btn`, **but `tests/test_login.py` still hardcodes `LOGIN_URL = "http://127.0.0.1:8765/v1/index.html"`**. Even though the run metadata says `Target: http://127.0.0.1:8765/v2/index.html`, the browser opens **Demo Portal (v1)** (confirmed verbatim in the failure ARIA snapshot in screenshot `35`), times out waiting for `#account-email`, and fails **0/2**!
- **Minimal Fix:**
  1. Pass `rescan_url: str` from `routes/maintenance.py` (`rescan_snapshot.url`) into `analyze_rescan_for_maintenance` and `resolve_maintenance_clarification`, and forward `target_url=rescan_url` to `run_code_workflow(mode="repair", ...)`.
  2. Better yet, ALSO pass `WTA_TARGET_URL` into `runner/executor.py` + expose a `target_url` fixture (or update `maintenance_repair.txt` to update hardcoded URL constants to `target_url` when the rescanned URL differs from baseline).

---

### High Findings

#### H1. `runner/inspection.py` Omits `[role="status"]` and `[role="alert"]`, Making `demo_site/v2?bug=1` Uncatchable by Grounded Tests
- **Location:** [runner/inspection.py](file:///e:/KOLYA/genai/Project/runner/inspection.py#L12-L35) vs [demo_site/v2/index.html](file:///e:/KOLYA/genai/Project/demo_site/v2/index.html#L49)
- **Evidence:** Test 1 inspected `demo_site/v1` and returned only 7 interactive controls (`E1`–`E7`); `<p id="status-message" role="status">` and `<p id="catalog-status" role="status">` were completely omitted.
- **Why It Matters for Grading:** `demo_site/v2/index.html?bug=1` intentionally skips login validation and writes `"Welcome, "` instead of `"Invalid email or password."` into `#status-message`. Because Layer 4 Locator Grounding forbids unverified selectors, grounded tests cannot bind `#status-message` and therefore **cannot expose the `?bug=1` bug** required by the rubric's *"failing assertions catch real application bugs"* check.
- **Minimal Fix:** Add `'[role="status"]'`, `'[role="alert"]'` to `INTERACTIVE_SELECTOR` in `runner/inspection.py:12-35`.

#### H2. Maintenance LLM Calls Are Dropped From `model_calls` Telemetry & Uncaught `ModelProviderError` Returns HTTP 500
- **Location:** [backend/app/routes/maintenance.py](file:///e:/KOLYA/genai/Project/backend/app/routes/maintenance.py#L214-L226), [backend/app/routes/maintenance.py](file:///e:/KOLYA/genai/Project/backend/app/routes/maintenance.py#L283-L292), [backend/app/maintenance/repair_service.py](file:///e:/KOLYA/genai/Project/backend/app/maintenance/repair_service.py#L62-L69), [backend/app/agents/coder.py](file:///e:/KOLYA/genai/Project/backend/app/agents/coder.py#L285-L315)
- **Evidence:** After running a full maintenance ambiguity clarification + AI repair in Test 6, SQLite `model_calls` contained **0 maintenance rows** (`[('coder_generate', 'coder', 2, 10542), ('coder_revise', 'coder', 2, 7966), ('test_cases', None, 3, 12068)]`). Also, when Ollama/provider is unreachable, `routes/maintenance.py` only catches `NotImplementedError`—letting `ModelProviderError` bubble up as HTTP 500.
- **Minimal Fix:** Return `usage` from `draft_ambiguity_clarification` (or accept `save_usage`), accept `save_usage` in `repair_service.py`, pass a `ModelCallRecorder(..., agent_role="maintenance")` from `routes/maintenance.py`, and catch `ModelOutputError` (502) and `OllamaError` (503).

#### H3. `routes/assistant.py:public_workflow()` Strips `evidence_summary`, Disabling Frontend `<EvidencePanel>`
- **Location:** [backend/app/routes/assistant.py](file:///e:/KOLYA/genai/Project/backend/app/routes/assistant.py#L17-L22) vs [frontend/src/components/TestCaseReview.tsx](file:///e:/KOLYA/genai/Project/frontend/src/components/TestCaseReview.tsx#L165)
- **Evidence:** Test 2 confirmed `EvidencePanel visible: False` on `07_planner_generated_test_cases.png` even though the frontend explicitly parses `evidence_summary`, `clarification_meta`, and `tool_audit_log` in `frontend/src/api/client.ts:439-444` and renders `<EvidencePanel>`.
- **Minimal Fix:** Include `"evidence_summary"`, `"clarification_meta"`, and `"tool_audit_log"` in `public_workflow()`.

#### H4. Planner Model Calls Are Logged Without `agent_role="planner"` → Telemetry Shows `AGENT: UNASSIGNED`
- **Location:** [backend/app/workflow.py](file:///e:/KOLYA/genai/Project/backend/app/workflow.py#L74-L83)
- **Evidence:** Screenshot `40_history_side_by_side_diff.png` displays a stat card titled **`AGENT: UNASSIGNED`** (`3 new · 12,068 tokens`) right beside `AGENT: CODER`.
- **Minimal Fix:** Pass `agent_role="planner"` in `state["repository"].add_model_call(..., agent_role="planner")`.

#### H5. Two Broken Unit Tests on PR #6 (`pytest backend runner` → `2 failed, 233 passed, 20 skipped`)
- **Location:** [backend/tests/test_executions_api.py](file:///e:/KOLYA/genai/Project/backend/tests/test_executions_api.py#L153-L158) and [backend/tests/test_maintenance_api.py](file:///e:/KOLYA/genai/Project/backend/tests/test_maintenance_api.py#L217-L222)
- **Evidence:** Both `test_missing_execution_engine_returns_503` and `test_missing_engine_returns_503` expect HTTP 503 without mocking Member 2's now-implemented engines (one returns 200; the other attempts to reach local Ollama and throws `ModelProviderError`).
- **Minimal Fix:** Patch `execute_approved_code` and `repair_service.analyze_rescan_for_maintenance` with `side_effect=NotImplementedError` inside those two tests.

---

### Medium Findings

#### M1. Primary `locator_strategy` Still Prefers Brittle `#id` Over `data-testid` and `role+name`
- **Location:** [runner/inspection.py](file:///e:/KOLYA/genai/Project/runner/inspection.py#L79-L88) and [runner/inspection.py](file:///e:/KOLYA/genai/Project/runner/inspection.py#L265-L272)
- **Evidence:** On `https://stds.eng.cu.edu.eg/` (screenshot `44_stds_03_...png` & `48_stds_full_03_...png`), `candidate_locators[0]` properly ranked `{"kind": "role", "role": "link", "name": "Forgot Password?"}`, yet `locator_strategy` still chose `{"kind": "css", "selector": "#ext-gen32"}` and `#ext-gen24` (auto-generated ExtJS IDs!). On `demo_site/v1`, it chose `#email-input` instead of `data-testid="login-email"`.
- **Minimal Fix:** Prioritize `data-testid`/`data-test`/`data-qa`, then verified unique `role+name`, then `label`/`placeholder`, before `#id` (and rank dynamic IDs matching `^(ext-gen|react-select|mui-|ember|ctl00)` last).

#### M2. `routes/code.py` Sends Unselected Page Elements to Coder Instead of Scoping to `plan.content["element_ids"]`
- **Location:** [backend/app/routes/code.py](file:///e:/KOLYA/genai/Project/backend/app/routes/code.py#L159-L171)
- **Evidence:** `generate_code` passes `frozen_elements=frozen_elements(snapshot)` without passing `selected_element_ids=list(plan.content.get("element_ids") or [])`, bypassing the `ScopedToolDispatcher` scope restriction added in PR #3 and sending unselected catalog elements into login code generation.
- **Minimal Fix:** Pass `selected_element_ids=list(plan.content.get("element_ids") or [])` to `run_coder(...)`.

#### M3. Sandbox Loads Unneeded Third-Party Pytest Plugins & Permits Non-HTTP Schemes (`ws://`, `file://`)
- **Location:** [runner/executor.py](file:///e:/KOLYA/genai/Project/runner/executor.py#L183-L193) and [runner/conftest_template.py](file:///e:/KOLYA/genai/Project/runner/conftest_template.py#L58-L69)
- **Evidence:** Test 8A proved `conftest.py` **does** override `pytest-playwright`'s `page` fixture and blocks outbound HTTP fetches (`evil_hits=[]`, `blocked_origins=['http://127.0.0.1:53903']`). However, because `-p no:playwright` is omitted, `pytest-playwright` still appends `[chromium]` to every test name and `langsmith`/`allure` plugins load inside the sandbox. Also `conftest_template.py:60` executes `if parts.scheme not in ("http", "https"): route.continue_()`, which passes through `ws://`, `wss://`, and `file://` rather than restricting passthrough to `("data", "blob", "about")`.
- **Minimal Fix:** Add `"-p", "no:playwright"` (or `"-p", "no:all"` if feasible, at minimum `"-p", "no:playwright", "-p", "no:langsmith"`) and change `conftest_template.py:60` to `if parts.scheme in ("data", "blob", "about"): route.continue_()`.

#### M4. `runner/inspection.py` Exposes `display:none` Elements & Does Not Traverse `<iframe>` Controls
- **Location:** [runner/inspection.py](file:///e:/KOLYA/genai/Project/runner/inspection.py#L222-L314)
- **Evidence:** Confirmed by 10-Site Weakness Benchmark (`audit_e2e_suite.py`): Site 08 exposed hidden `#adv-token` (`display:none`) and Site 09 skipped iframe login widgets.

#### M5. Frontend `readErrorMessage()` Discards Array-Shaped FastAPI `422` Errors
- **Location:** [frontend/src/api/client.ts](file:///e:/KOLYA/genai/Project/frontend/src/api/client.ts#L116-L135) vs [backend/app/routes/maintenance.py](file:///e:/KOLYA/genai/Project/backend/app/routes/maintenance.py#L171)
- **Evidence:** `validate_selections()` returns `detail: list[str]`; `client.ts` only checks string or dict `detail`, falling back to generic `"API request failed (422)."` instead of joining the array messages.

---

### Low / UI Polish Findings (Caught Visually in Screenshots)

- **L1. Clipped Validation Checklist Table (`CodeReviewPage` sidebar):** In screenshots `11`, `37`, and `48`, the **Locator grounding** table inside `.code-side` clips the `Status` column (`Unique` cut off to `Ui`, `Status` header cut off to `Stat`) and wraps locators mid-word across 6+ lines. *(Fix: add `overflow-x: auto` wrapper or stack Locator expression below Property name in narrow sidebar layout.)*
- **L2. Raw `fingerprint` & `candidate_locators` JSON Stretches Inspection Page:** In [InspectedElementsList.tsx](file:///e:/KOLYA/genai/Project/frontend/src/components/InspectedElementsList.tsx#L183-L192) (screenshot `44_stds_03_...png`), rendering the new PR #6 `fingerprint` and `candidate_locators` objects verbatim stretches the panel to ~1800px height with empty whitespace beneath `Page preview`. *(Fix: exclude `fingerprint`/`candidate_locators` from default `<dl>` or fold them into a collapsed `<details>`.)*
- **L3. Overlapping Test Title & Duration + Duplicate ID Prefix in `TestRunsPage`:** In screenshot `18`, long `TC-002` names overlap `218 ms`, and `Tests to run` prints `TC-001 — TC-001: ...` when Planner prefixes titles with the test ID. *(Fix: add `min-width: 0; overflow-wrap: anywhere` to `.run-case-title`, and strip redundant leading `${test.id}:` in the label.)*
- **L4. Floating `Skip to main content` Link & Clipped Conversation Box:** In screenshots `21`, `32`, and `40`, `.skip-link` occasionally remains visually focused on the left edge after navigation, and the `Session conversation` container on `HistoryPage` clips the top line of the earliest message.

---

## 5. SQLite Storage & Telemetry Audit Summary

Directly inspected `e2e_pr6.db` after all 7 demo-site tests (including a full backend process restart mid-session):
- **Foreign Key Integrity (`PRAGMA foreign_key_check`):** **0 violations** (`[]`).
- **Immutability & Persistence:** Session, inspections, frozen snapshots, test plans, code versions (`v1`–`v8` including restored `v1`), and execution runs all persisted cleanly across full backend restart.
- **Row Counts Verified:** `sessions=2`, `inspections=4`, `inspection_snapshots=3`, `test_suites=2`, `artifact_versions=11`, `execution_runs=7`, `execution_case_results=13`, `maintenance_reports=1`, `model_calls=7`.
- **Timing Separation:** Browser execution time (`7 runs`, `avg 5.20 s`, `total 36.4 s`) is cleanly separated from model response time (`7 calls`, `avg 15.7 s`, `30,576 tokens`)—except that maintenance LLM calls are missing (H2) and Planner calls are bucketed under `unassigned` (H4).

---

## 6. Complete Artifact Inventory

- **Videos Directory:** [pr6_e2e_evidence/videos](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/videos) (11 `.webm` recordings)
- **Screenshots Directory:** [pr6_e2e_evidence/screenshots](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/screenshots) (53 full-page `.png` screenshots, `01` through `49`)
- **Raw Run JSON Logs:** [part1_state.json](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/part1_state.json), [part2_state.json](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/part2_state.json), [part3_state.json](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/part3_state.json), [part3b_state.json](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/pr6_e2e_evidence/part3b_state.json)
