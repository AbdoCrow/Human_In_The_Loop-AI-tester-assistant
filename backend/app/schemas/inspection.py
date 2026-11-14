from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from backend.app.schemas.elements import InspectedElement
from runner.inspection import validate_url


class InspectionRequest(BaseModel):
    session_id: str = Field(min_length=1)
    url: str

    @field_validator("url")
    @classmethod
    def validate_page_url(cls, value: str) -> str:
        return validate_url(value)


class Preview(BaseModel):
    image_base64: str = Field(min_length=1)
    viewport_width: int = Field(gt=0)
    viewport_height: int = Field(gt=0)


class InspectionResponse(BaseModel):
    inspection_id: str
    url: str
    inspected_at: datetime
    elements: list[InspectedElement]
    preview: Preview
