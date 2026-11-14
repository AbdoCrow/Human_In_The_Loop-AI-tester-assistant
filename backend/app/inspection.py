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
    captured_page = await runner.inspect(url)
    inspection = InspectionResponse(
        inspection_id=uuid4().hex,
        inspected_at=datetime.now(timezone.utc),
        **captured_page,
    )

    # Store the complete validated capture only after the runner succeeds.
    session.inspections.insert(0, inspection)
    session.inspection_id = inspection.inspection_id
    session.selected_element_ids.clear()
    session.testing_goal = None

    return inspection
