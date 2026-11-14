from datetime import datetime, timezone
from uuid import uuid4

from backend.app.schemas.inspection import InspectionResponse
from backend.app.schemas.sessions import Session
from runner.main import InspectionRunner


async def inspect_session_page(
    runner: InspectionRunner,
    session: Session,
    url: str,
) -> InspectionResponse:
    inspection_id = uuid4().hex
    captured_page = await runner.inspect(url, inspection_id)
    inspection = InspectionResponse(
        inspection_id=inspection_id,
        inspected_at=datetime.now(timezone.utc),
        **captured_page,
    )

    # Store the complete validated capture only after the runner succeeds.
    session.inspections.insert(0, inspection)
    session.inspection_id = inspection.inspection_id
    session.selected_element_ids.clear()
    session.testing_goal = None

    return inspection


async def refresh_session_preview(
    runner: InspectionRunner,
    session: Session,
    inspection_id: str,
    scroll_delta_x: float,
    scroll_delta_y: float,
) -> InspectionResponse:
    captured_page = await runner.refresh_preview(
        inspection_id, scroll_delta_x, scroll_delta_y,
    )
    inspection = InspectionResponse(
        inspection_id=inspection_id,
        inspected_at=datetime.now(timezone.utc),
        **captured_page,
    )

    for index, saved_inspection in enumerate(session.inspections):
        if saved_inspection.inspection_id == inspection_id:
            session.inspections[index] = inspection
            break

    available_ids = {element.element_id for element in inspection.elements}
    session.selected_element_ids = [
        element_id for element_id in session.selected_element_ids
        if element_id in available_ids
    ]
    return inspection
