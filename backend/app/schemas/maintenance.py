"""Shared Phase 2 schemas for website rescanning, locator diffing, and assisted maintenance.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from backend.app.schemas.artifacts import CodeArtifactPayload, ValidationReport


LocatorChangeStatus = Literal[
    "unchanged",
    "locator_changed_clear",
    "ambiguous",
    "removed",
]
MaintenanceReportStatus = Literal[
    "clean",
    "clarification_required",
    "proposal_ready",
    "applied",
    "rejected",
]


class CandidateEvidence(BaseModel):
    """One candidate replacement element observed during a rescan."""

    rescan_element_id: str
    label: str
    role: str | None = None
    locator_strategy: dict[str, object] | None = None
    python_locator: str | None = None
    match_count: int = Field(ge=0)
    total_score: float = Field(ge=0, le=1)
    # Per-signal breakdown (attr, text, role_tag, dom_path, spatial) for reviewability.
    signal_scores: dict[str, float] = Field(default_factory=dict)
    evidence_notes: list[str] = Field(default_factory=list)


class LocatorDiffItem(BaseModel):
    """Comparison of a baseline POM element against the rescanned page."""

    baseline_element_id: str
    pom_property_name: str
    old_label: str
    old_locator: str
    affected_test_ids: list[str] = Field(default_factory=list)
    status: LocatorChangeStatus
    recommended_candidate: CandidateEvidence | None = None
    candidates: list[CandidateEvidence] = Field(default_factory=list)
    score_margin: float | None = None
    explanation: str | None = None


class MaintenanceRescanRequest(BaseModel):
    code_version_id: str = Field(min_length=1)
    # Optional override URL when evaluating against a modified website URL (e.g. demo_site/v2).
    url: str | None = None


class AmbiguitySelection(BaseModel):
    baseline_element_id: str = Field(min_length=1)
    selected_rescan_element_id: str | None = None
    guidance: str | None = Field(default=None, max_length=1000)


class MaintenanceClarifyRequest(BaseModel):
    selections: list[AmbiguitySelection] = Field(min_length=1)


class MaintenanceDecisionRequest(BaseModel):
    decision: Literal["approve_repair", "reject_repair"]
    note: str | None = Field(default=None, max_length=1000)


class MaintenanceReportResponse(BaseModel):
    report_id: str
    session_id: str
    baseline_snapshot_id: str
    rescan_inspection_id: str
    # Frozen copy of the rescan, set by the server. The repaired code version is
    # validated against and bound to exactly this evidence.
    rescan_snapshot_id: str | None = None
    code_version_id: str
    status: MaintenanceReportStatus
    created_at: datetime
    diff_items: list[LocatorDiffItem] = Field(default_factory=list)
    clarification_question: str | None = None
    proposed_code: CodeArtifactPayload | None = None
    proposed_validation: ValidationReport | None = None
    proposed_unified_diff: str | None = None
    applied_code_version_id: str | None = None
