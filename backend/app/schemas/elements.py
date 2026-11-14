from pydantic import BaseModel, ConfigDict, Field


class BoundingBox(BaseModel):
    x: float = Field(allow_inf_nan=False)
    y: float = Field(allow_inf_nan=False)
    width: float = Field(ge=0, allow_inf_nan=False)
    height: float = Field(ge=0, allow_inf_nan=False)


class InspectedElement(BaseModel):
    # Keep additional discovery fields instead of filtering them out of responses.
    model_config = ConfigDict(extra="allow")

    element_id: str
    label: str
    role: str | None = None
    locator: str
    match_count: int = Field(ge=0)
    bounding_box: BoundingBox | None = None
