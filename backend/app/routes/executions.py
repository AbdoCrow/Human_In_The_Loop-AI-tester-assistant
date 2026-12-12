"""Phase 2 FastAPI routes for isolated Playwright execution runs and result retrieval.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)
"""

from fastapi import APIRouter, HTTPException, Request, status

from backend.app.schemas.execution import (
    ExecutionRequest,
    ExecutionRunDetail,
    ExecutionRunSummary,
)


router = APIRouter(tags=["executions"])


@router.post("/sessions/{session_id}/executions", response_model=ExecutionRunDetail)
async def run_approved_tests(
    session_id: str,
    payload: ExecutionRequest,
    request: Request,
) -> ExecutionRunDetail:
    # TODO(Member 3): Enforce server-side gate: verify `code_version_id` belongs to
    # `session_id`, has `approval_status == "approved"`, and `validation.passed == True`
    # (return HTTP 409 otherwise). Then call Member 2's isolated execution controller,
    # persist `execution_runs` + `execution_case_results` (keeping `execution_duration_ms`
    # separate from model response time), and return `ExecutionRunDetail`.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement POST /sessions/{session_id}/executions",
    )


@router.get("/sessions/{session_id}/executions", response_model=list[ExecutionRunSummary])
async def list_execution_runs(
    session_id: str,
    request: Request,
) -> list[ExecutionRunSummary]:
    # TODO(Member 3): Return execution run summaries ordered newest-first for this session.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement GET /sessions/{session_id}/executions",
    )


@router.get("/sessions/{session_id}/executions/{run_id}", response_model=ExecutionRunDetail)
async def get_execution_run(
    session_id: str,
    run_id: str,
    request: Request,
) -> ExecutionRunDetail:
    # TODO(Member 3): Load full run details including per-case results, tracebacks, and screenshots.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement GET /sessions/{session_id}/executions/{run_id}",
    )
