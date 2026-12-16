from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, StringConstraints


MissingDetailType = Literal["expected_outcome", "business_rule", "test_data", "scope"]


class DraftModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EvidenceSummary(DraftModel):
    observed_facts: list[str] = Field(default_factory=list, max_length=12)
    confirmed_business_rules: list[str] = Field(default_factory=list, max_length=12)
    explicit_assumptions: list[str] = Field(default_factory=list, max_length=8)


class TestStep(DraftModel):
    action: str = Field(min_length=1, max_length=500)
    expected_result: str = Field(min_length=1, max_length=500)
    element_id: str | None = Field(default=None, max_length=64)


class CaseDraft(DraftModel):
    title: str = Field(min_length=1, max_length=160)
    type: Literal["Positive", "Negative", "Boundary"]
    priority: Literal["High", "Medium", "Low"]
    objective: str = Field(min_length=1, max_length=500)
    element_ids: list[str] = Field(min_length=1, max_length=20)
    preconditions: list[str] = Field(max_length=8)
    test_data: list[Annotated[str, StringConstraints(strip_whitespace=False)]] = Field(max_length=8)
    steps: list[TestStep] = Field(min_length=1, max_length=12)
    final_expected_result: str = Field(min_length=1, max_length=500)


class TestCase(CaseDraft):
    test_id: str = Field(pattern=r"^TC-\d{3}$")


class Clarification(DraftModel):
    status: Literal["missing_requirements"]
    question: str = Field(min_length=1, max_length=1500)
    missing_detail_type: MissingDetailType | None = None
    relevant_element_ids: list[str] = Field(default_factory=list, max_length=20)


class CaseDrafts(DraftModel):
    status: Literal["ready_for_review"]
    evidence_summary: EvidenceSummary = Field(default_factory=EvidenceSummary)
    test_cases: list[CaseDraft] = Field(min_length=1, max_length=8)


class DesignReply(RootModel[Clarification | CaseDrafts]):
    pass


class WorkflowRequest(DraftModel):
    action: Literal["design", "clarify", "approve_cases", "reopen_cases", "load_plan"] = "design"
    revision: int | None = Field(default=None, ge=1)
    # Only for `load_plan`: the saved test plan version to bring back into review.
    plan_version_id: str | None = Field(default=None, max_length=200)
    additional_requirements: str | None = Field(default=None, max_length=2000)
    approved_cases: list[TestCase] = Field(default_factory=list, max_length=8)
