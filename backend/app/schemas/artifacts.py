"""Shared Phase 2 schemas for versioned test plans, generated Playwright code, and diffs.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from backend.app.schemas.inspection import InspectionResponse

ArtifactType = Literal["test_plan", "playwright_code"]
ApprovalStatus = Literal["pending_review", "approved", "rejected"]
SourceAction = Literal[
    "ai_generated",
    "human_edit",
    "feedback_revision",
    "maintenance_repair",
    "restored",
]


class LocatorCheckResult(BaseModel):
    """Validation result for a single Page Object locator against frozen evidence."""

    property_name: str
    element_id: str | None = None
    locator_expression: str
    status: Literal["verified_unique", "live_checked", "missing", "non_unique", "unverified"]
    match_count: int | None = None
    detail: str | None = None


class ValidationReport(BaseModel):
    """Result of the 4-layer pre-execution validator + Assertion Integrity Auditor."""

    passed: bool
    syntax_ok: bool
    security_ok: bool
    pom_structure_ok: bool
    locators_verified: bool
    assertions_intact: bool = True
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    locator_checks: list[LocatorCheckResult] = Field(default_factory=list)


class CodeArtifactPayload(BaseModel):
    """Structured Playwright Python Page Object Model + pytest spec payload."""

    model_config = ConfigDict(str_strip_whitespace=False)

    page_object_filename: str = Field(min_length=1, max_length=120)
    page_object_code: str = Field(min_length=1)
    test_spec_filename: str = Field(min_length=1, max_length=120)
    test_spec_code: str = Field(min_length=1)
    # Maps Page Object attribute name -> observed element_id (e.g. {"email_input": "E1"}).
    element_bindings: dict[str, str] = Field(default_factory=dict)
    change_summary: str | None = None

class InspectionSnapshot(BaseModel):
    """Frozen, immutable copy of an inspection cited as evidence by a version."""

    snapshot_id: str
    session_id: str
    source_inspection_id: str
    url: str
    created_at: datetime
    content_sha256: str
    inspection: InspectionResponse

class SuiteSummary(BaseModel):
    """A test suite: the plan and code lineage for one testing goal on one page.

    Version numbers, parents, diffs and restores never cross suite boundaries.
    """

    suite_id: str
    session_id: str
    name: str
    testing_goal: str | None = None
    url: str | None = None
    created_at: datetime
    latest_plan_version: int | None = None
    latest_code_version: int | None = None
    version_count: int = 0


class ArtifactVersionSummary(BaseModel):
    version_id: str
    session_id: str
    suite_id: str
    inspection_id: str
    snapshot_id: str | None = None
    artifact_type: ArtifactType
    version_number: int = Field(ge=1)
    parent_version_id: str | None = None
    restored_from_version_id: str | None = None
    source_action: SourceAction
    approval_status: ApprovalStatus
    approved_at: datetime | None = None
    created_at: datetime


class ArtifactVersionDetail(ArtifactVersionSummary):
    validation: ValidationReport | None = None
    content: dict[str, object]
    canonical_text: str


class DiffLine(BaseModel):
    kind: Literal["context", "added", "removed"]
    old_line_no: int | None = None
    new_line_no: int | None = None
    text: str


class ArtifactDiffResponse(BaseModel):
    artifact_type: ArtifactType
    from_version: int
    to_version: int
    unified_diff: str
    lines: list[DiffLine] = Field(default_factory=list)


class CodeGenerateRequest(BaseModel):
    plan_version_id: str = Field(min_length=1)


class CodeReviseRequest(BaseModel):
    code_version_id: str = Field(min_length=1)
    feedback: str = Field(min_length=1, max_length=4000)
    execution_run_id: str | None = None


class CodeEditRequest(BaseModel):
    page_object_code: str = Field(min_length=1)
    test_spec_code: str = Field(min_length=1)
    element_bindings: dict[str, str] = Field(default_factory=dict)


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=1000)
