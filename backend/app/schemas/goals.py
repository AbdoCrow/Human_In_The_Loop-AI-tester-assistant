from pydantic import BaseModel, Field, field_validator


MAX_GOAL_LENGTH = 2000
MAX_SELECTED_ELEMENTS = 200


class ScopeRequest(BaseModel):
    """The scope the tester decides: which page, which elements, which goal."""

    inspection_id: str = Field(min_length=1)
    selected_element_ids: list[str] = Field(
        default_factory=list,
        max_length=MAX_SELECTED_ELEMENTS,
    )
    testing_goal: str | None = Field(default=None, max_length=MAX_GOAL_LENGTH)

    @field_validator("testing_goal", mode="before")
    @classmethod
    def clean_testing_goal(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None

        return value

    @field_validator("selected_element_ids")
    @classmethod
    def clean_selected_element_ids(cls, value: list[str]) -> list[str]:
        cleaned = [element_id.strip() for element_id in value]

        if any(not element_id for element_id in cleaned):
            raise ValueError("Selected element IDs must not be empty.")

        # Drop duplicates but keep the order the tester selected them in.
        return list(dict.fromkeys(cleaned))


class ScopeResponse(BaseModel):
    inspection_id: str
    selected_element_ids: list[str]
    testing_goal: str | None