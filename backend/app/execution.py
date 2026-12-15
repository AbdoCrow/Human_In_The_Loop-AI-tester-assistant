"""Backend execution controller bridging FastAPI routes and the isolated Playwright worker.

Owner: Member 2 (Browser Runner, Sandbox & Maintenance Engine Lead)
"""

import asyncio
import uuid
from datetime import datetime, timezone

from backend.app.schemas.artifacts import CodeArtifactPayload
from backend.app.schemas.execution import ExecutionCaseResult, ExecutionRunDetail
from runner.executor import run_isolated_pytest


_VALID_CASE_STATUSES = {"passed", "failed", "error", "skipped"}


def _coerce_case(raw: dict[str, object]) -> ExecutionCaseResult:
    status = raw.get("status")
    if status not in _VALID_CASE_STATUSES:
        status = "error"
    try:
        duration_ms = float(raw.get("duration_ms") or 0.0)
    except (TypeError, ValueError):
        duration_ms = 0.0
    return ExecutionCaseResult(
        test_id=str(raw.get("test_id") or raw.get("nodeid") or "unknown"),
        title=str(raw.get("title") or raw.get("test_id") or raw.get("nodeid") or "unknown"),
        status=status,
        duration_ms=max(duration_ms, 0.0),
        error_message=raw.get("error_message"),
        traceback=raw.get("traceback"),
        screenshot_base64=raw.get("screenshot_base64"),
    )


def _run_status(timed_out: bool, report: dict[str, object] | None, cases: list[ExecutionCaseResult]) -> str:
    if timed_out:
        return "timeout"
    if report is None or not cases:
        return "error"
    statuses = {case.status for case in cases}
    if "failed" in statuses:
        return "failed"
    if "error" in statuses:
        return "error"
    return "passed"


async def execute_approved_code(
    *,
    session_id: str,
    code_version_id: str,
    target_url: str,
    code_payload: CodeArtifactPayload,
    test_ids: list[str] | None = None,
) -> ExecutionRunDetail:
    """Run an already-approved code version via `runner.executor.run_isolated_pytest`.

    The sandbox subprocess performs zero model work, so its wall-clock duration is the
    browser/test `execution_duration_ms` reported here, kept separate from model time.
    Timeouts and worker crashes are returned as an `error`/`timeout` run rather than
    raising, so the FastAPI backend stays up.
    """
    run_id = uuid.uuid4().hex
    started_at = datetime.now(timezone.utc)

    try:
        # Run the blocking subprocess off the event loop.
        output = await asyncio.to_thread(
            run_isolated_pytest,
            target_url=target_url,
            page_object_filename=code_payload.page_object_filename,
            page_object_code=code_payload.page_object_code,
            test_spec_filename=code_payload.test_spec_filename,
            test_spec_code=code_payload.test_spec_code,
            test_ids=test_ids,
        )
    except Exception as error:
        return ExecutionRunDetail(
            run_id=run_id,
            session_id=session_id,
            code_version_id=code_version_id,
            target_url=target_url,
            status="error",
            started_at=started_at,
            finished_at=datetime.now(timezone.utc),
            execution_duration_ms=0.0,
            passed_count=0,
            failed_count=0,
            total_count=0,
            stdout="",
            stderr=f"{type(error).__name__}: {error}",
            blocked_origins=[],
            cases=[],
        )

    finished_at = datetime.now(timezone.utc)
    report = output.report if isinstance(output.report, dict) else None
    raw_cases = report.get("cases", []) if report else []
    cases = [_coerce_case(item) for item in raw_cases if isinstance(item, dict)]
    blocked_origins = [str(origin) for origin in (report.get("blocked_origins", []) if report else [])]

    passed_count = sum(1 for case in cases if case.status == "passed")
    failed_count = sum(1 for case in cases if case.status in ("failed", "error"))

    return ExecutionRunDetail(
        run_id=run_id,
        session_id=session_id,
        code_version_id=code_version_id,
        target_url=target_url,
        status=_run_status(output.timed_out, report, cases),
        started_at=started_at,
        finished_at=finished_at,
        execution_duration_ms=output.execution_duration_ms,
        passed_count=passed_count,
        failed_count=failed_count,
        total_count=len(cases),
        stdout=output.stdout or "",
        stderr=output.stderr or "",
        blocked_origins=blocked_origins,
        cases=cases,
    )
