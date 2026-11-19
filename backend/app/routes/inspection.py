import logging
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Request, status
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from pydantic import ValidationError

from backend.app.inspection import inspect_session_page, refresh_session_preview
from backend.app.routes.sessions import require_session
from backend.app.schemas.inspection import InspectionRequest, InspectionResponse, PreviewRequest
from runner.main import PreviewUnavailableError


router = APIRouter()
logger = logging.getLogger(__name__)


@contextmanager
def inspection_errors():
    try:
        yield
    except PreviewUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except PlaywrightTimeoutError as error:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Page inspection timed out. Try again.",
        ) from error
    except PlaywrightError as error:
        logger.exception("Browser inspection failed")
        error_lines = str(error).strip().splitlines()
        reason = error_lines[0] if error_lines else "No browser error details were returned."

        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Browser inspection failed: {reason}",
        ) from error
    except RuntimeError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(error),
        ) from error
    except ValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The runner returned an invalid inspection.",
        ) from error


@router.post(
    "/inspections",
    response_model=InspectionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_inspection(
    payload: InspectionRequest,
    request: Request,
) -> InspectionResponse:
    session = require_session(request, payload.session_id)
    runner = request.app.state.inspection_runner

    with inspection_errors():
        inspection = await inspect_session_page(runner, session, payload.url)

        # The session was updated in memory; write it to the database.
        request.app.state.repository.save_session(session)
        return inspection


@router.post("/inspections/{inspection_id}/preview", response_model=InspectionResponse)
async def refresh_preview(
    inspection_id: str,
    payload: PreviewRequest,
    request: Request,
) -> InspectionResponse:
    session = require_session(request, payload.session_id)

    if not any(item.inspection_id == inspection_id for item in session.inspections):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Inspection not found in this session.",
        )

    with inspection_errors():
        inspection = await refresh_session_preview(
            request.app.state.inspection_runner,
            session,
            inspection_id,
            payload.scroll_delta_x,
            payload.scroll_delta_y,
        )

    request.app.state.repository.replace_inspection(payload.session_id, inspection)
    return inspection
