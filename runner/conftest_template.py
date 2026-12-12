"""System-controlled pytest + Playwright harness template copied into each sandbox workspace.

Owner: Member 2 (Browser Runner, Sandbox & Maintenance Engine Lead)

TODO(Member 2):
Implement `RENDERED_CONFTEST_SOURCE` (or turn this module into the exact `conftest.py`
template copied into the ephemeral test directory) with:
1. Visible Chromium launch (`headless=False`, configurable `slow_mo` for human review).
2. Strict Origin Allowlist via `context.route("**/*", handler)` comparing `urlsplit(url)`
   against `os.environ["WTA_ALLOWED_ORIGIN"]`; abort unauthorized origins and record them
   in `blocked_origins`.
3. Per-test hooks (`pytest_runtest_makereport`) capturing:
   - pass/fail/error status, duration_ms, error_message, and formatted traceback
   - PNG screenshot (base64) at test end / failure
4. Session-finish writer serializing structured JSON to `os.environ["WTA_REPORT_PATH"]`.
"""

CONFTEST_TEMPLATE = '''
# TODO(Member 2): Implement visible Chromium fixture, strict origin allowlist via
# `context.route("**/*", ...)`, per-test screenshot capture, and `run_report.json` output.
'''
