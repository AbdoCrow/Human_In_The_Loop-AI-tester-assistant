# Post-Fix Live Verification, `automationexercise.com` Edge Cases & Multi-File Maintainability Report

**Changes Applied:** 14 files changed (`+217 / -16` lines total, including 4 new regression unit tests — strictly scoped to Critical C1–C4 and High H1–H5 fixes)  
**Runtime Tested:** Default host Python (`C:\Python314\python.exe`, **no virtualenv workaround needed**), Qwen Cloud (`qwen4-35b-a3b`), FastAPI + SQLite, React 19 + Vite 7  
**Recorded Media Produced:** **8 new `.webm` videos** + **27 new full-page `.png` screenshots**

---

## 1. Summary of Minimal Fixes Applied & Live Verification

| ID | File(s) Fixed | Root Cause & Minimal Fix | Live Post-Fix Verification |
| :---: | :--- | :--- | :---: |
| **C1** | [runner/executor.py](file:///e:/KOLYA/genai/Project/runner/executor.py#L183-L214) | Replaced `"-I"` (which disabled user site-packages) with `"-E", "-P", "-X", "utf8"`. | **PASS** — Default host Python ran visible Chromium tests cleanly (`2/2 passed`). |
| **C2** | [runner/executor.py](file:///e:/KOLYA/genai/Project/runner/executor.py#L203-L214), [backend/app/execution.py](file:///e:/KOLYA/genai/Project/backend/app/execution.py#L119-L120) | Added `-X utf8`, `encoding="utf-8", errors="replace"`, and `output.stdout or ""` so Playwright's `×` (`0xd7`) never crashes `subprocess` with `UnicodeDecodeError` → HTTP 500. | **PASS** — Real failing `expect(...).to_have_text(...)` returned HTTP 200 with red failure card, `14 × ...` traceback, and screenshot (`1/2 passed`). |
| **C3** | [backend/app/maintenance/repair_service.py](file:///e:/KOLYA/genai/Project/backend/app/maintenance/repair_service.py#L45-L195), [backend/app/routes/maintenance.py](file:///e:/KOLYA/genai/Project/backend/app/routes/maintenance.py#L214-L315), [backend/app/prompts/maintenance_repair.txt](file:///e:/KOLYA/genai/Project/backend/app/prompts/maintenance_repair.txt#L14-L21) | Threaded `rescan_url` into `run_code_workflow(mode="repair", target_url=rescan_url)` and updated repair prompt so `LOGIN_URL` updates from `/v1/` to `/v2/`. | **PASS** — Repaired `v4` diff updated `LOGIN_URL` to `/v2/index.html` and passed **2/2** on `demo_site/v2/index.html`. |
| **C4** *(bonus caught during retest)* | [backend/app/agents/coder.py](file:///e:/KOLYA/genai/Project/backend/app/agents/coder.py#L241-L259) | `unchanged_bindings` matched by stale `old_eid` before canonical locator, causing `#status-message` (v1 `E4` → v2 `E5`) to rebind to newly inserted `#guest-signin-btn` (v2 `E4`). Fixed to match by canonical locator first. | **PASS** — `#status-message` stayed intact (`E4 → E5`) while Email & Sign In updated cleanly (`+4/-4` diff). |
| **H1** | [runner/inspection.py](file:///e:/KOLYA/genai/Project/runner/inspection.py#L19-L36) | Added `'[role="alert"]'` and `'[role="status"]'` to `INTERACTIVE_SELECTOR`. | **PASS** — `demo_site/v1` now captures 9 elements incl. `#status-message` & `#catalog-status`. Running approved `v4` on `v2/index.html?bug=1` **caught the real bug**: `TC-001 passed`, `TC-002 failed` (`Expected: 'Invalid email or password.'`, `Actual: 'Welcome, '`). |
| **H2** | [backend/app/routes/maintenance.py](file:///e:/KOLYA/genai/Project/backend/app/routes/maintenance.py#L214-L315), [backend/app/maintenance/repair_service.py](file:///e:/KOLYA/genai/Project/backend/app/maintenance/repair_service.py#L45-L195) | Wired `ModelCallRecorder` for `maintenance_clarify` (`planner`) and `maintenance_repair` (`coder`) + mapped `ModelOutputError → 502`, `OllamaError → 503`. | **PASS** — Both maintenance calls appear in SQLite `model_calls` and the Telemetry UI table. |
| **H3** | [backend/app/routes/assistant.py](file:///e:/KOLYA/genai/Project/backend/app/routes/assistant.py#L17-L25) | Preserved `evidence_summary`, `clarification_meta`, and `tool_audit_log` in `public_workflow()`. | **PASS** — `<EvidencePanel>` renders visibly with **Observed facts**, **Confirmed rules**, and **Assumptions** badges. |
| **H4** | [backend/app/workflow.py](file:///e:/KOLYA/genai/Project/backend/app/workflow.py#L77-L82) | Passed `agent_role="planner"` in `usage_saver()`. | **PASS** — Telemetry dashboard shows **`AGENT: PLANNER`** + **`AGENT: CODER`** (zero `AGENT: UNASSIGNED`). |
| **H5** | [backend/tests/test_executions_api.py](file:///e:/KOLYA/genai/Project/backend/tests/test_executions_api.py#L153-L159), [backend/tests/test_maintenance_api.py](file:///e:/KOLYA/genai/Project/backend/tests/test_maintenance_api.py#L217-L234) | Patched engines with `NotImplementedError` in the two `503` stub tests + added 4 targeted regression tests. | **PASS** — `pytest backend runner`: **239 passed, 0 failed, 20 skipped**; `audit_e2e_suite.py`: **92.0% (Grade A, 0 FAIL)**. |

---

## 2. `https://automationexercise.com/` Extra Edge Cases & Multi-File Maintainability Folder Results

### A. Live Real-Site Edge-Case Suites (3 Suites in One Session)

| Suite / Edge Case | Page URL | Observed Elements | Generated Files (4-Layer Validation) | Execution Result | Sandbox Blocked Origins | Video |
| :--- | :--- | :---: | :--- | :---: | :---: | :--- |
| **1. Homepage + Footer Subscription + Ad/Tracker Sandbox** | `https://automationexercise.com/` | 96 total (81 verified, 15 dup/unverified) | `pages/home_page.py` + `tests/test_home_subscription.py` (**PASS**) | **3/3 PASSED** (`13.3 s`) | **3 blocked** (`fonts.googleapis.com`, `pagead2.googlesyndication.com`, `static.cloudflareinsights.com`) | [ae_01_home_subscription.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/videos/ae_01_home_subscription.webm) |
| **2. Dual-Form Email Collision (`Login` vs `Signup`)** | `https://automationexercise.com/login` | 22 total (**22/22 verified**; disambiguated `input[data-qa=login-email]` vs `input[data-qa=signup-email]`) | `pages/login_page.py` + `tests/test_login_form_independence.py` (**PASS**) | **4/4 PASSED** (`7.08 s`) | **3 blocked** (same ad/font/analytics origins) | [ae_02_login_dual_form_edge_case.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/videos/ae_02_login_dual_form_edge_case.webm) |
| **3. Product Search & Submit** | `https://automationexercise.com/products` | 83 total (79 verified, 4 dup/unverified) | `pages/products_page.py` + `tests/test_products_search.py` (**PASS**) | **1/1 PASSED** (`6.50 s`) | **3 blocked** (same ad/font/analytics origins) | [ae_03_products_search.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/videos/ae_03_products_search.webm) |
| **4. Multi-Suite History & Telemetry** | All 3 suites in one session | 3 inspections, 3 suites | Separate version lineage per suite | 3/3 runs passed | Verified separate model vs browser timing | [ae_04_multisite_history.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/videos/ae_04_multisite_history.webm) |

### B. Multi-File Folder Maintainability Test (3 POMs + 3 Test Specs in ONE Shared Folder)
Co-located all 3 generated POMs (`pages/home_page.py`, `pages/login_page.py`, `pages/products_page.py`) and all 3 generated test specs (`tests/test_home_subscription.py`, `tests/test_login_form_independence.py`, `tests/test_products_search.py`) into ONE folder with `conftest.py` and ran `python -E -P -X utf8 -m pytest tests -v`:
- **Filename / Class / Import Collisions:** **0 collisions** (`pom_filename_collisions=False`, `spec_filename_collisions=False`).
- **Combined Folder Execution Result:** **`exit_code=0`, `8/8 PASSED` in `17.43 s`**, with `3` external ad/tracker origins blocked across all 3 files.
- **Maintainability Caveat to Keep in Mind:** Because each independent suite starts numbering at `TC-001`, all 3 co-located files contain a `test_tc_001_*` function. `conftest_template.py` keys reports by `item.nodeid` (safe—zero overwrite), but running `pytest tests -k tc_001` without specifying the file selects all 3 `TC-001` tests, and `TestRunsPage.tsx:346` keys `<CaseCard>` by `test.test_id` (safe today since each execution runs one suite, but should use `${test.test_id}-${index}` if cross-file folder runs are ever added to the UI).

---

## 3. Visual Verification Gallery

````carousel
![H1 + H3 Fixed: EvidencePanel badges + status banner test cases](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/screenshots/pf02_evidence_panel_rendered_and_status_cases.png)
<!-- slide -->
![C2 Fixed: Failing Playwright expect() renders red card, Unicode × traceback & screenshot (HTTP 200)](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/screenshots/pf05_c2_fixed_playwright_expect_failure_card_no_500.png)
<!-- slide -->
![C3 + C4 Fixed: Clean +4/-4 repair diff preserves #status-message (E4->E5) and updates URL to /v2/](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/screenshots/pf10_c3_c4_fixed_clean_v2_repair_diff.png)
<!-- slide -->
![C3 + C4 + C1 Fixed: Repaired v4 passes 2/2 on demo_site/v2 on default host Python](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/screenshots/pf11_c3_c4_fixed_repaired_v4_PASSED_2_of_2_on_v2.png)
<!-- slide -->
![H2 + H4 Fixed: Telemetry shows AGENT: PLANNER + AGENT: CODER and maintenance_clarify / maintenance_repair rows](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/screenshots/pf09_h2_h4_fixed_telemetry_planner_and_maintenance.png)
<!-- slide -->
![automationexercise.com/login: Dual-form edge case 4/4 PASSED + 3 third-party ad/tracker origins blocked](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/screenshots/ae02_login_05_visible_browser_run.png)
<!-- slide -->
![automationexercise.com: Multi-suite History & Telemetry across 3 suites (8 tests total)](C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/screenshots/ae04_multisite_3_suites_history_and_telemetry.png)
````

---

## 4. All Post-Fix Videos & Raw Artifacts
- **Post-fix Verification Videos:**
  - [pf01_h1_h3_c1_host_python_pass.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/videos/pf01_h1_h3_c1_host_python_pass.webm)
  - [pf02_c2_playwright_expect_failure_fixed.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/videos/pf02_c2_playwright_expect_failure_fixed.webm)
  - [pf03_c3_maintenance_v2_pass_and_telemetry.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/videos/pf03_c3_maintenance_v2_pass_and_telemetry.webm)
  - [pf04_c3_c4_v2_repaired_2_of_2_pass.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/videos/pf04_c3_c4_v2_repaired_2_of_2_pass.webm)
- **`automationexercise.com` Videos:**
  - [ae_01_home_subscription.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/videos/ae_01_home_subscription.webm)
  - [ae_02_login_dual_form_edge_case.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/videos/ae_02_login_dual_form_edge_case.webm)
  - [ae_03_products_search.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/videos/ae_03_products_search.webm)
  - [ae_04_multisite_history.webm](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/videos/ae_04_multisite_history.webm)
- **All 27 Post-Fix Screenshots:** [post_fix_e2e/screenshots](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/screenshots)
- **Raw JSON Logs:** [post_fix_verify_state.json](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/post_fix_verify_state.json), [automationexercise_and_v2_state.json](file:///C:/Users/Abdo/.gemini/antigravity/brain/5e592906-a702-4067-b626-50b799a8373c/post_fix_e2e/automationexercise_and_v2_state.json)
