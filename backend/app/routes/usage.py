from fastapi import APIRouter, HTTPException, Request, status

from backend.app.schemas.model_usage import UsageResponse


router = APIRouter()


@router.get("/sessions/{session_id}/usage", response_model=UsageResponse)
async def get_usage(
    session_id: str,
    request: Request,
    inspection_id: str | None = None,
) -> UsageResponse:
    repository = request.app.state.repository

    if not repository.session_exists(session_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found.",
        )

    # TODO(Member 3): Extend usage reporting for Phase 2 visibility:
    # - Include `agent_role` and `artifact_version_id` on model call records.
    # - Return browser/test execution timing statistics in a strictly separate field
    #   (never blended with model response time).
    return UsageResponse(
        summary=repository.get_usage_summary(session_id, inspection_id),
        calls=repository.list_model_calls(session_id, inspection_id),
    )