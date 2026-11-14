import logging

from fastapi import APIRouter, HTTPException, Request, status
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from pydantic import ValidationError

from backend.app.inspection import inspect_session_page
from backend.app.routes.sessions import require_session
from backend.app.schemas.inspection import InspectionRequest, InspectionResponse


router = APIRouter()
logger = logging.getLogger(__name__)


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

    try:
        return await inspect_session_page(runner, session, payload.url)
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
