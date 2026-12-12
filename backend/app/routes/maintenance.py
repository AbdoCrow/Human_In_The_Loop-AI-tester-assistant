"""Phase 2 FastAPI routes for rescanning modified pages and assisted test maintenance.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)
"""

from fastapi import APIRouter, HTTPException, Request, status

from backend.app.schemas.maintenance import (
    MaintenanceClarifyRequest,
    MaintenanceDecisionRequest,
    MaintenanceReportResponse,
    MaintenanceRescanRequest,
)


router = APIRouter(tags=["maintenance"])


@router.post(
    "/sessions/{session_id}/maintenance/rescan",
    response_model=MaintenanceReportResponse,
)
async def rescan_and_analyze(
    session_id: str,
    payload: MaintenanceRescanRequest,
    request: Request,
) -> MaintenanceReportResponse:
    # TODO(Member 3): Trigger a new InspectionRunner capture of the target URL (stored as
    # a new inspection row without mutating the baseline snapshot), invoke Member 2's
    # `repair_service` to compare baseline vs. rescan fingerprints, persist the
    # `maintenance_reports` record, and return either clean, clarification_required, or
    # proposal_ready status.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement POST /sessions/{session_id}/maintenance/rescan",
    )


@router.post(
    "/sessions/{session_id}/maintenance/{report_id}/clarify",
    response_model=MaintenanceReportResponse,
)
async def clarify_ambiguous_change(
    session_id: str,
    report_id: str,
    payload: MaintenanceClarifyRequest,
    request: Request,
) -> MaintenanceReportResponse:
    # TODO(Member 3): Apply the tester's candidate selection or guidance for ambiguous/removed
    # elements, invoke Member 2's repair orchestrator + Member 1's Coder repair patcher and
    # Assertion Integrity Auditor, update the report, and return the proposed diff for approval.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement POST /sessions/{session_id}/maintenance/{report_id}/clarify",
    )


@router.post(
    "/sessions/{session_id}/maintenance/{report_id}/decision",
    response_model=MaintenanceReportResponse,
)
async def decide_proposed_repair(
    session_id: str,
    report_id: str,
    payload: MaintenanceDecisionRequest,
    request: Request,
) -> MaintenanceReportResponse:
    # TODO(Member 3): Enforce separate approval gates:
    # - On `approve_repair`: save the validated repaired POM/spec as a new immutable
    #   `playwright_code` version with `source_action="maintenance_repair"` and
    #   `approval_status="pending_review"` (so rerunning requires an explicit second approval!).
    # - On `reject_repair`: mark report rejected and keep the previous code version untouched.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement POST /sessions/{session_id}/maintenance/{report_id}/decision",
    )
