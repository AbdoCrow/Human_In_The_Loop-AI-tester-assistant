"""Shared Phase 2 schemas for isolated Playwright test execution runs.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


ExecutionStatus = Literal["passed", "failed", "error", "timeout"]
CaseExecutionStatus = Literal["passed", "failed", "error", "skipped"]


class ExecutionRequest(BaseModel):
    code_version_id: str = Field(min_length=1)
    # Optional subset of approved test IDs (e.g. affected tests after maintenance repair).
    test_ids: list[str] | None = None


class ExecutionCaseResult(BaseModel):
    test_id: str
    title: str
    status: CaseExecutionStatus
    duration_ms: float = Field(ge=0)
    error_message: str | None = None
    traceback: str | None = None
    screenshot_base64: str | None = None


class ExecutionRunSummary(BaseModel):
    run_id: str
    session_id: str
    code_version_id: str
    target_url: str
    status: ExecutionStatus
    started_at: datetime
    finished_at: datetime | None = None
    # Strictly browser/test execution time; never blended with model response_time_ms.
    execution_duration_ms: float = Field(ge=0)
    passed_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    total_count: int = Field(ge=0)


class ExecutionRunDetail(ExecutionRunSummary):
    stdout: str = ""
    stderr: str = ""
    blocked_origins: list[str] = Field(default_factory=list)
    cases: list[ExecutionCaseResult] = Field(default_factory=list)
