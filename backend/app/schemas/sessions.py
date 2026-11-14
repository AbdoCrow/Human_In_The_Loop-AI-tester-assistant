from pydantic import BaseModel, Field

from backend.app.schemas.inspection import InspectionResponse


class CreatedSession(BaseModel):
    session_id: str


class Session(BaseModel):
    session_id: str
    inspections: list[InspectionResponse] = Field(default_factory=list)
    inspection_id: str | None = None
    selected_element_ids: list[str] = Field(default_factory=list)
    testing_goal: str | None = None
    assistant_messages: list[dict[str, object] | str] = Field(default_factory=list)
