from fastapi import APIRouter, HTTPException, Request, status

from backend.app.schemas.model_usage import UsageResponse


router = APIRouter()


@router.get("/sessions/{session_id}/usage", response_model=UsageResponse)
async def get_usage(
    session_id: str,
    request: Request,
    inspection_id: str | None = None,
) -> UsageResponse:
    """Model telemetry and browser execution telemetry, kept in strictly separate fields.

    `summary`, `summary_by_agent_role` and `calls` come only from model calls;
    `execution` comes only from isolated test runs. Neither is ever blended into the other.
    """
    repository = request.app.state.repository

    if not repository.session_exists(session_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found.",
        )

    return UsageResponse(
        summary=repository.get_usage_summary(session_id, inspection_id),
        summary_by_agent_role=repository.get_usage_summary_by_agent_role(session_id, inspection_id),
        calls=repository.list_model_calls(session_id, inspection_id),
        execution=repository.get_execution_telemetry(session_id, inspection_id),
    )
