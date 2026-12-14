from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

AgentRole = Literal["planner", "coder"]

class ModelUsage(BaseModel):
    """What one model call cost, as reported by the model integration."""

    model: str = Field(min_length=1)
    provider: str | None = None
    # Hardware or API setup used for the call, e.g. "local, 8 GB GPU" or "free-tier API".
    setup: str | None = None
    prompt_tokens: int | None = Field(default=None, ge=0)
    completion_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    # True when the counts were estimated, not reported by the provider or runtime.
    tokens_estimated: bool = False
    # Model time only, kept separate from browser and test execution time.
    response_time_ms: float = Field(ge=0, allow_inf_nan=False)
    # True when a stored answer was reused instead of calling the model again.
    reused: bool = False


class ModelCallRecord(ModelUsage):
    call_id: int
    session_id: str
    inspection_id: str | None = None
    element_ids: list[str] = Field(default_factory=list)
    purpose: str | None = None
    agent_role: AgentRole | None = None
    artifact_version_id: str | None = None
    created_at: datetime


class ModelUsageSummary(BaseModel):
    call_count: int
    fresh_call_count: int
    reused_call_count: int
    total_tokens: int | None
    tokens_estimated: bool
    average_response_time_ms: float | None
    # Mean total tokens per fresh call (reused answers excluded, like the latency average).
    average_total_tokens: float | None = None


class ExecutionTelemetrySummary(BaseModel):
    """Browser/test execution timing only. Never blended with model response time."""

    run_count: int = 0
    passed_run_count: int = 0
    failed_run_count: int = 0
    error_run_count: int = 0
    timeout_run_count: int = 0
    total_case_count: int = 0
    total_execution_duration_ms: float = 0.0
    average_execution_duration_ms: float | None = None
    max_execution_duration_ms: float | None = None


class UsageResponse(BaseModel):
    """Per-call usage plus the summary the tester sees for a session or page."""

    summary: ModelUsageSummary
    calls: list[ModelCallRecord]
    # Same rules as `summary`, grouped by agent role; Phase 1 calls appear as "unassigned".
    summary_by_agent_role: dict[str, ModelUsageSummary] = Field(default_factory=dict)
    execution: ExecutionTelemetrySummary = Field(default_factory=ExecutionTelemetrySummary)
