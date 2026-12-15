"""Orchestrates website rescan comparison, ambiguity clarification, and repair proposals.

Owner: Member 2 (Browser Runner, Sandbox & Maintenance Engine Lead)
"""

from collections.abc import Callable
import difflib
import uuid
from datetime import datetime, timezone

from backend.app.agents.code_graph import run_code_workflow
from backend.app.agents.coder import draft_ambiguity_clarification
from backend.app.maintenance.diff_engine import diff_inspections
from backend.app.schemas.artifacts import CodeArtifactPayload
from backend.app.schemas.maintenance import (
    AmbiguitySelection,
    LocatorDiffItem,
    MaintenanceReportResponse,
)
from backend.app.schemas.model_usage import ModelUsage


def _unified_diff(old: CodeArtifactPayload, new: CodeArtifactPayload) -> str:
    """Render a combined unified diff of the Page Object and test spec for review."""
    sections: list[str] = []
    for old_name, old_code, new_name, new_code in (
        (old.page_object_filename, old.page_object_code, new.page_object_filename, new.page_object_code),
        (old.test_spec_filename, old.test_spec_code, new.test_spec_filename, new.test_spec_code),
    ):
        diff = difflib.unified_diff(
            old_code.splitlines(),
            new_code.splitlines(),
            fromfile=f"a/{old_name}",
            tofile=f"b/{new_name}",
            lineterm="",
        )
        section = "\n".join(diff)
        if section:
            sections.append(section)
    return "\n".join(sections)


def _expected_test_ids(affected_tests_by_element: dict[str, list[str]]) -> list[str]:
    return sorted({test_id for ids in affected_tests_by_element.values() for test_id in ids})


async def _build_repair_proposal(
    *,
    base: dict[str, object],
    confirmed_changes: list[LocatorDiffItem],
    current_code: CodeArtifactPayload,
    rescan_elements: list[dict[str, object]],
    affected_tests_by_element: dict[str, list[str]],
    rescan_url: str = "",
    save_repair_usage: Callable[[ModelUsage], None] | None = None,
) -> MaintenanceReportResponse:
    """Hand verified/confirmed changes to the Coder repair workflow and attach the proposal.

    Delegates to Member 1's bounded Coder -> Validator loop in `repair` mode, which runs
    `propose_maintenance_repair` plus the 4-layer validator and the Assertion Integrity
    Auditor (strict assertions on repair) with up to two self-correction retries.
    """
    if not confirmed_changes:
        return MaintenanceReportResponse(**base, status="clean")

    result = await run_code_workflow(
        mode="repair",
        target_url=rescan_url,
        frozen_elements=rescan_elements,
        expected_test_ids=_expected_test_ids(affected_tests_by_element),
        current_code=current_code,
        confirmed_changes=confirmed_changes,
        save_usage=save_repair_usage,
    )
    return MaintenanceReportResponse(
        **base,
        status="proposal_ready",
        proposed_code=result.artifact,
        proposed_validation=result.validation,
        proposed_unified_diff=_unified_diff(current_code, result.artifact),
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
    rescan_url: str = "",
    save_clarify_usage: Callable[[ModelUsage], None] | None = None,
    save_repair_usage: Callable[[ModelUsage], None] | None = None,
) -> MaintenanceReportResponse:
    """Compare baseline snapshot vs. rescan and produce clean/clarification/proposal report."""
    diff_items = diff_inspections(
        baseline_elements=baseline_elements,
        rescan_elements=rescan_elements,
        element_bindings=current_code.element_bindings,
        affected_tests_by_element=affected_tests_by_element,
    )
    base: dict[str, object] = {
        "report_id": uuid.uuid4().hex,
        "session_id": session_id,
        "baseline_snapshot_id": baseline_snapshot_id,
        "rescan_inspection_id": rescan_inspection_id,
        "code_version_id": code_version_id,
        "created_at": datetime.now(timezone.utc),
        "diff_items": diff_items,
    }

    statuses = {item.status for item in diff_items}
    if statuses <= {"unchanged"}:
        return MaintenanceReportResponse(**base, status="clean")

    # Anything uncertain or missing must go to the tester before touching code.
    needs_clarification = [item for item in diff_items if item.status in ("ambiguous", "removed")]
    if needs_clarification:
        question = await draft_ambiguity_clarification(
            ambiguous_items=needs_clarification,
            target_url=rescan_url,
            save_usage=save_clarify_usage,
        )
        return MaintenanceReportResponse(
            **base,
            status="clarification_required",
            clarification_question=question,
        )

    confirmed = [item for item in diff_items if item.status == "locator_changed_clear"]
    return await _build_repair_proposal(
        base=base,
        confirmed_changes=confirmed,
        current_code=current_code,
        rescan_elements=rescan_elements,
        affected_tests_by_element=affected_tests_by_element,
        rescan_url=rescan_url,
        save_repair_usage=save_repair_usage,
    )


async def resolve_maintenance_clarification(
    *,
    existing_report: MaintenanceReportResponse,
    selections: list[AmbiguitySelection],
    current_code: CodeArtifactPayload,
    rescan_elements: list[dict[str, object]],
    rescan_url: str = "",
    save_clarify_usage: Callable[[ModelUsage], None] | None = None,
    save_repair_usage: Callable[[ModelUsage], None] | None = None,
) -> MaintenanceReportResponse:
    """Apply tester candidate selections for ambiguous elements and build the repair proposal."""
    selection_by_id = {selection.baseline_element_id: selection for selection in selections}

    updated_items: list[LocatorDiffItem] = []
    for item in existing_report.diff_items:
        selection = selection_by_id.get(item.baseline_element_id)
        if item.status in ("ambiguous", "removed") and selection and selection.selected_rescan_element_id:
            chosen = next(
                (c for c in item.candidates if c.rescan_element_id == selection.selected_rescan_element_id),
                None,
            )
            if chosen is not None and chosen.match_count == 1:
                explanation = f"Tester selected {chosen.rescan_element_id}."
                if selection.guidance:
                    explanation = f"{explanation} {selection.guidance}"
                item = item.model_copy(update={
                    "status": "locator_changed_clear",
                    "recommended_candidate": chosen,
                    "explanation": explanation,
                })
        updated_items.append(item)

    base: dict[str, object] = {
        "report_id": existing_report.report_id,
        "session_id": existing_report.session_id,
        "baseline_snapshot_id": existing_report.baseline_snapshot_id,
        "rescan_inspection_id": existing_report.rescan_inspection_id,
        "code_version_id": existing_report.code_version_id,
        "created_at": existing_report.created_at,
        "diff_items": updated_items,
    }

    unresolved = [item for item in updated_items if item.status in ("ambiguous", "removed")]
    if unresolved:
        question = await draft_ambiguity_clarification(
            ambiguous_items=unresolved,
            target_url=rescan_url,
            save_usage=save_clarify_usage,
        )
        return MaintenanceReportResponse(
            **base,
            status="clarification_required",
            clarification_question=question,
        )

    confirmed = [
        item
        for item in updated_items
        if item.status == "locator_changed_clear" and item.recommended_candidate is not None
    ]
    affected_tests_by_element = {item.baseline_element_id: item.affected_test_ids for item in updated_items}
    return await _build_repair_proposal(
        base=base,
        confirmed_changes=confirmed,
        current_code=current_code,
        rescan_elements=rescan_elements,
        affected_tests_by_element=affected_tests_by_element,
        rescan_url=rescan_url,
        save_repair_usage=save_repair_usage,
    )
