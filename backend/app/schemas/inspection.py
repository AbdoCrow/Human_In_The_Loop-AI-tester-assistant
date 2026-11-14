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
    scroll_x: float = Field(allow_inf_nan=False)
    scroll_y: float = Field(allow_inf_nan=False)
    page_width: int = Field(gt=0)
    page_height: int = Field(gt=0)


class PreviewRequest(BaseModel):
    session_id: str = Field(min_length=1)
    scroll_delta_x: float = Field(default=0, allow_inf_nan=False)
    scroll_delta_y: float = Field(default=0, allow_inf_nan=False)


class InspectionResponse(BaseModel):
    inspection_id: str
    url: str
    inspected_at: datetime
    elements: list[InspectedElement]
    preview: Preview
