"""Phase 2 FastAPI routes for isolated Playwright execution runs and result retrieval.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)

`POST /executions` is the server-side run gate: only an approved, validated code
version of this session can reach the isolated worker, always against the URL
frozen in its evidence snapshot.
"""

from fastapi import APIRouter, HTTPException, Request, status

from backend.app.execution import execute_approved_code
from backend.app.routes.common import (
    code_payload,
    get_repository,
    plan_test_ids,
    repository_errors,
    require_session,
    require_snapshot,
    require_version_id,
)
from backend.app.schemas.execution import (
    ExecutionRequest,
    ExecutionRunDetail,
    ExecutionRunSummary,
)


router = APIRouter(tags=["executions"])


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail=detail)


@router.post("/sessions/{session_id}/executions", response_model=ExecutionRunDetail)
async def run_approved_tests(
    session_id: str,
    payload: ExecutionRequest,
    request: Request,
) -> ExecutionRunDetail:
    repository = get_repository(request)
    version = require_version_id(repository, session_id, payload.code_version_id, "playwright_code")

    # --- Run gate: every check happens on the server, before the worker starts. ---
    if version.approval_status != "approved":
        raise _conflict(
            f"Code version {version.version_number} is {version.approval_status}; "
            "approve it for execution first.",
        )
    if version.validation is None or not version.validation.passed:
        # Approval already requires this; re-checked in case stored data was altered.
        raise _conflict(f"Code version {version.version_number} did not pass pre-execution validation.")

    test_ids = payload.test_ids
    if test_ids is not None:
        if not test_ids:
            raise HTTPException(
                422,
                detail="test_ids must be omitted or name at least one test.",
            )
        known = plan_test_ids(repository, session_id, version)
        unknown = sorted(set(test_ids) - set(known)) if known else []
        if unknown:
            raise HTTPException(
                422,
                detail=f"Unknown test IDs for this code version: {', '.join(unknown)}",
            )

    # Target comes from frozen evidence, never from the client.
    snapshot = require_snapshot(repository, session_id, version.snapshot_id)

    try:
        run = await execute_approved_code(
            session_id=session_id,
            code_version_id=version.version_id,
            target_url=snapshot.url,
            code_payload=code_payload(version),
            test_ids=test_ids,
        )
    except NotImplementedError as error:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The isolated execution engine is not available yet.",
        ) from error

    if run.session_id != session_id or run.code_version_id != version.version_id:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            detail="The execution worker returned a result for a different session or version.",
        )

    with repository_errors():
        # Re-checks approval inside the write transaction.
        return repository.save_execution_run(session_id, run)


@router.get("/sessions/{session_id}/executions", response_model=list[ExecutionRunSummary])
async def list_execution_runs(
    session_id: str,
    request: Request,
) -> list[ExecutionRunSummary]:
    """Run summaries for this session, newest first."""
    with repository_errors():
        return get_repository(request).list_execution_runs(session_id)


@router.get("/sessions/{session_id}/executions/{run_id}", response_model=ExecutionRunDetail)
async def get_execution_run(
    session_id: str,
    run_id: str,
    request: Request,
) -> ExecutionRunDetail:
    """Full run details: per-case results, tracebacks and screenshots."""
    repository = get_repository(request)
    require_session(repository, session_id)
    run = repository.get_execution_run(session_id, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Execution run not found in this session.")
    return run
