"""System-controlled pytest + Playwright harness copied into each sandbox workspace.

Owner: Member 2 (Browser Runner, Sandbox & Maintenance Engine Lead)

`CONFTEST_TEMPLATE` is written verbatim as `conftest.py` into the ephemeral test
directory by `runner.executor`. It must stay self-contained (standard library and
Playwright only): the sandbox runs under `python -I` with a stripped environment and
no access to this repository on `sys.path`.

It provides a visible Chromium `page` fixture, a strict same-origin request allowlist
via `context.route`, per-test screenshots and timings, and writes a structured JSON
run report to the path given in `WTA_REPORT_PATH`.
"""

CONFTEST_TEMPLATE = r'''
import base64
import json
import os
import re
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import sync_playwright


_blocked_origins = set()
_case_reports = {}

_TEST_ID_PATTERN = re.compile(r"tc[_-]?0*(\d+)", re.IGNORECASE)


def _allowed_origin():
    return os.environ.get("WTA_ALLOWED_ORIGIN", "").strip()


def _derive_test_id(name):
    match = _TEST_ID_PATTERN.search(name)
    if match:
        return "TC-{:03d}".format(int(match.group(1)))
    return name


@pytest.fixture(scope="session")
def _sandbox_browser():
    # Visible window so a human reviewer can watch the approved run; slow_mo is optional.
    slow_mo = int(os.environ.get("WTA_SLOW_MO", "0") or "0")
    launch_kwargs = {"headless": False, "slow_mo": slow_mo}
    if os.environ.get("WTA_CLOUD_CONTAINER") == "1":
        launch_kwargs["args"] = [
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
        ]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(**launch_kwargs)
        try:
            yield browser
        finally:
            browser.close()


def _install_origin_allowlist(context):
    allowed = _allowed_origin()

    def handler(route):
        parts = urlsplit(route.request.url)
        if parts.scheme not in ("http", "https"):
            route.continue_()
            return
        origin = "{}://{}".format(parts.scheme, parts.netloc)
        if allowed and origin == allowed:
            route.continue_()
        else:
            _blocked_origins.add(origin)
            route.abort()

    context.route("**/*", handler)


@pytest.fixture
def page(_sandbox_browser):
    context = _sandbox_browser.new_context()
    _install_origin_allowlist(context)
    page = context.new_page()
    page.set_default_timeout(int(os.environ.get("WTA_TEST_TIMEOUT_MS", "15000") or "15000"))
    try:
        yield page
    finally:
        context.close()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    entry = _case_reports.setdefault(item.nodeid, {
        "nodeid": item.nodeid,
        "test_id": _derive_test_id(item.name),
        "title": item.name,
        "status": "passed",
        "duration_ms": 0.0,
        "error_message": None,
        "traceback": None,
        "screenshot_base64": None,
    })

    if report.when == "call":
        entry["duration_ms"] = round(report.duration * 1000, 3)

    if report.failed:
        entry["status"] = "error" if report.when in ("setup", "teardown") else "failed"
        if call.excinfo is not None:
            entry["error_message"] = "{}: {}".format(call.excinfo.typename, call.excinfo.value)
        entry["traceback"] = str(report.longrepr)
    elif report.skipped and entry["status"] == "passed":
        entry["status"] = "skipped"

    # Capture a screenshot at the end of the call (pass or fail) or on a setup failure.
    if report.when == "call" or (report.when == "setup" and report.failed):
        page = item.funcargs.get("page")
        if page is not None:
            try:
                entry["screenshot_base64"] = base64.b64encode(page.screenshot()).decode("ascii")
            except Exception:
                entry["screenshot_base64"] = None


def pytest_sessionfinish(session, exitstatus):
    report_path = os.environ.get("WTA_REPORT_PATH")
    if not report_path:
        return
    payload = {
        "schema": "wta-run-report/1",
        "blocked_origins": sorted(_blocked_origins),
        "cases": list(_case_reports.values()),
    }
    with open(report_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
'''
