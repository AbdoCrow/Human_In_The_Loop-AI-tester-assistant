from fastapi import APIRouter, HTTPException, Request, status

from backend.app.routes.sessions import require_session
from backend.app.schemas.goals import ScopeRequest, ScopeResponse


router = APIRouter()


@router.post("/sessions/{session_id}/scope", response_model=ScopeResponse)
async def save_scope(
    session_id: str,
    payload: ScopeRequest,
    request: Request,
) -> ScopeResponse:
    session = require_session(request, session_id)

    inspection = next(
        (item for item in session.inspections
         if item.inspection_id == payload.inspection_id),
        None,
    )

    if inspection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Inspection not found in this session.",
        )

    # The scope may only point at elements this inspection actually observed.
    available_ids = {element.element_id for element in inspection.elements}
    unknown_ids = [
        element_id for element_id in payload.selected_element_ids
        if element_id not in available_ids
    ]

    if unknown_ids:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown element IDs for this inspection: {', '.join(unknown_ids)}.",
        )

    request.app.state.repository.update_session_state(
        session_id,
        payload.inspection_id,
        payload.selected_element_ids,
        payload.testing_goal,
    )

    return ScopeResponse(
        inspection_id=payload.inspection_id,
        selected_element_ids=payload.selected_element_ids,
        testing_goal=payload.testing_goal,
    )