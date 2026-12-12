"""Orchestrates website rescan comparison, ambiguity clarification, and repair proposals.

Owner: Member 2 (Browser Runner, Sandbox & Maintenance Engine Lead)
"""

from backend.app.schemas.artifacts import CodeArtifactPayload
from backend.app.schemas.maintenance import (
    AmbiguitySelection,
    LocatorDiffItem,
    MaintenanceReportResponse,
)


async def analyze_rescan_for_maintenance(
    *,
    session_id: str,
    baseline_snapshot_id: str,
    baseline_elements: list[dict[str, object]],
    rescan_inspection_id: str,
    rescan_elements: list[dict[str, object]],
    code_version_id: str,
    current_code: CodeArtifactPayload,
    affected_tests_by_element: dict[str, list[str]],
) -> MaintenanceReportResponse:
    """Compare baseline snapshot vs. rescan and produce clean/clarification/proposal report.

    TODO(Member 2):
    - Call `diff_engine.diff_inspections(...)`.
    - If all items are `unchanged`: return `status="clean"`.
    - If any item is `ambiguous` or `removed`: call Member 1's `draft_ambiguity_clarification`
      and return `status="clarification_required"` without guessing or patching code.
    - If all changed items are `locator_changed_clear`: call Member 1's
      `propose_maintenance_repair` + `validate_generated_code` (with Assertion Integrity Audit)
      and return `status="proposal_ready"` with `proposed_unified_diff`.
    """
    raise NotImplementedError("TODO(Member 2): implement analyze_rescan_for_maintenance")


async def resolve_maintenance_clarification(
    *,
    existing_report: MaintenanceReportResponse,
    selections: list[AmbiguitySelection],
    current_code: CodeArtifactPayload,
    rescan_elements: list[dict[str, object]],
) -> MaintenanceReportResponse:
    """Apply tester candidate selections for ambiguous elements and build the repair proposal.

    TODO(Member 2):
    - Bind each tester-confirmed `selected_rescan_element_id` onto the corresponding
      `LocatorDiffItem`, invoke Member 1's `propose_maintenance_repair` + validator +
      Assertion Integrity Auditor, and return an updated `proposal_ready` report.
    """
    _ = LocatorDiffItem
    raise NotImplementedError("TODO(Member 2): implement resolve_maintenance_clarification")
