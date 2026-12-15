"""Phase 2 FastAPI routes for rescanning modified pages and assisted test maintenance.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)

Flow: rescan -> (clean | clarification_required -> clarify | proposal_ready) -> decision.

Two separate human gates: `approve_repair` only creates a new `pending_review`
code version; running it still needs `POST /code/versions/{n}/approve`.
"""

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, status

from backend.app.maintenance import repair_service
from backend.app.model_adapter import ModelOutputError, OllamaError
from backend.app.persistence import SessionRepository
from backend.app.routes.common import (
    PLAN_LINK_KEY,
    ModelCallRecorder,
    code_payload,
    frozen_elements,
    get_repository,
    plan_test_ids,
    repository_errors,
    require_session,
    require_snapshot,
    require_version_id,
    session_lock,
)
from backend.app.routes.inspection import inspection_errors
from backend.app.schemas.artifacts import ArtifactVersionDetail, CodeArtifactPayload
from backend.app.schemas.inspection import InspectionResponse
from backend.app.schemas.maintenance import (
    MaintenanceClarifyRequest,
    MaintenanceDecisionRequest,
    MaintenanceReportResponse,
    MaintenanceRescanRequest,
)
from backend.app.validators.code_validator import validate_generated_code
from backend.app.versioning import render_canonical_text, unified_text_diff
from runner.inspection import validate_url


router = APIRouter(tags=["maintenance"])

_INITIAL_STATUSES = {"clean", "clarification_required", "proposal_ready"}
_NEEDS_TESTER = {"ambiguous", "removed"}
# What a report is about; the engine may never change these.
_ENGINE_IDENTITY_FIELDS = (
    "report_id",
    "session_id",
    "baseline_snapshot_id",
    "rescan_inspection_id",
    "code_version_id",
    "created_at",
)


# Helpers

def _engine_unavailable() -> HTTPException:
    return HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The maintenance diff/repair engine is not available yet.",
    )


def _bad_engine_result(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_502_BAD_GATEWAY, detail=f"Maintenance engine: {detail}")


def require_report(
    repository: SessionRepository,
    session_id: str,
    report_id: str,
) -> MaintenanceReportResponse:
    require_session(repository, session_id)
    report = repository.get_maintenance_report(session_id, report_id)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Maintenance report not found in this session.")
    return report


def affected_tests_by_element(
    repository: SessionRepository,
    session_id: str,
    code_version: ArtifactVersionDetail,
) -> dict[str, list[str]]:
    """Baseline element_id -> approved test IDs that use it (from the linked plan)."""
    plan_id = code_version.content.get(PLAN_LINK_KEY)
    plan = repository.get_artifact_version_by_id(session_id, plan_id) if isinstance(plan_id, str) else None
    affected: dict[str, set[str]] = {}
    for case in (plan.content.get("test_cases") or []) if plan else []:
        element_ids = set(case.get("element_ids") or [])
        element_ids.update(step["element_id"] for step in case.get("steps") or [] if step.get("element_id"))
        for element_id in element_ids:
            affected.setdefault(str(element_id), set()).add(str(case["test_id"]))
    return {element_id: sorted(test_ids) for element_id, test_ids in affected.items()}


def check_engine_identity(report: MaintenanceReportResponse, **expected: object) -> None:
    """The engine must not change which session, evidence or code a report is about."""
    for name, value in expected.items():
        if getattr(report, name) != value:
            raise _bad_engine_result(f"report field {name!r} does not match the request.")


def finalize_proposal(
    report: MaintenanceReportResponse,
    *,
    current: ArtifactVersionDetail,
    current_code: CodeArtifactPayload,
    rescan_elements: list[dict[str, object]],
    expected_test_ids: list[str],
) -> MaintenanceReportResponse:
    """Server-side verdict on a repair: strict validation + diff, never the engine's own."""
    if report.status != "proposal_ready":
        return report.model_copy(update={
            "proposed_code": None,
            "proposed_validation": None,
            "proposed_unified_diff": None,
        })
    if report.proposed_code is None:
        raise _bad_engine_result("proposal_ready without proposed code.")

    validation = validate_generated_code(
        report.proposed_code,
        rescan_elements,
        expected_test_ids,
        previous_code=current_code,
        strict_assertions=True,
    )
    diff = unified_text_diff(
        current.canonical_text,
        render_canonical_text("playwright_code", report.proposed_code.model_dump()),
        from_label=f"playwright_code_v{current.version_number}",
        to_label="proposed_repair",
    )
    return report.model_copy(update={"proposed_validation": validation, "proposed_unified_diff": diff})


def validate_selections(report: MaintenanceReportResponse, payload: MaintenanceClarifyRequest) -> None:
    """Tester choices must answer every open item, using only that item's own candidates."""
    open_items = {item.baseline_element_id: item for item in report.diff_items if item.status in _NEEDS_TESTER}
    seen: set[str] = set()
    problems: list[str] = []

    for selection in payload.selections:
        item = open_items.get(selection.baseline_element_id)
        if item is None:
            problems.append(f"{selection.baseline_element_id} is not an ambiguous or removed element in this report.")
            continue
        if selection.baseline_element_id in seen:
            problems.append(f"{selection.baseline_element_id} is answered more than once.")
        seen.add(selection.baseline_element_id)

        candidate_ids = {candidate.rescan_element_id for candidate in item.candidates}
        if selection.selected_rescan_element_id is not None:
            if selection.selected_rescan_element_id not in candidate_ids:
                problems.append(
                    f"{selection.selected_rescan_element_id} is not a candidate for "
                    f"{selection.baseline_element_id}."
                )
        elif not (selection.guidance or "").strip():
            problems.append(f"Choose a candidate or give guidance for {selection.baseline_element_id}.")

    missing = sorted(set(open_items) - seen)
    if missing:
        problems.append(f"Unanswered elements: {', '.join(missing)}.")
    if problems:
        raise HTTPException(422, detail=problems)


# Routes

@router.post("/sessions/{session_id}/maintenance/rescan", response_model=MaintenanceReportResponse)
async def rescan_and_analyze(
    session_id: str,
    payload: MaintenanceRescanRequest,
    request: Request,
) -> MaintenanceReportResponse:
    """Capture the (possibly modified) page and compare it with the code's frozen baseline."""
    repository = get_repository(request)
    current = require_version_id(repository, session_id, payload.code_version_id, "playwright_code")
    if current.approval_status != "approved":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"Code version {current.version_number} is {current.approval_status}; "
                   "only approved tests can be maintained.",
        )
    baseline = require_snapshot(repository, session_id, current.snapshot_id)

    try:
        url = validate_url(payload.url or baseline.url)
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from error

    # New inspection row only: the tester's active inspection, selection and goal stay as they are.
    rescan_inspection_id = uuid4().hex
    with inspection_errors():
        captured = await request.app.state.inspection_runner.inspect(url, rescan_inspection_id)
        rescan = InspectionResponse(
            inspection_id=rescan_inspection_id,
            inspected_at=datetime.now(timezone.utc),
            **captured,
        )
    with repository_errors():
        repository.add_inspection(session_id, rescan)
        rescan_snapshot = repository.freeze_snapshot(session_id, rescan_inspection_id)

    current_code = code_payload(current)
    rescan_elements = frozen_elements(rescan_snapshot)
    bound_ids = list(dict.fromkeys(current_code.element_bindings.values()))
    clarify_recorder = ModelCallRecorder(
        repository, session_id, rescan_inspection_id,
        bound_ids, "maintenance_clarify", agent_role="planner",
    )
    repair_recorder = ModelCallRecorder(
        repository, session_id, rescan_inspection_id,
        bound_ids, "maintenance_repair", agent_role="coder",
    )
    try:
        report = await repair_service.analyze_rescan_for_maintenance(
            session_id=session_id,
            baseline_snapshot_id=baseline.snapshot_id,
            baseline_elements=frozen_elements(baseline),
            rescan_inspection_id=rescan_inspection_id,
            rescan_elements=rescan_elements,
            code_version_id=current.version_id,
            current_code=current_code,
            affected_tests_by_element=affected_tests_by_element(repository, session_id, current),
            rescan_url=rescan_snapshot.url,
            save_clarify_usage=clarify_recorder,
            save_repair_usage=repair_recorder,
        )
    except NotImplementedError as error:
        raise _engine_unavailable() from error
    except ModelOutputError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    except OllamaError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error

    check_engine_identity(
        report,
        session_id=session_id,
        baseline_snapshot_id=baseline.snapshot_id,
        rescan_inspection_id=rescan_inspection_id,
        code_version_id=current.version_id,
    )
    if report.status not in _INITIAL_STATUSES:
        raise _bad_engine_result(f"a new report cannot start as {report.status!r}.")

    report = finalize_proposal(
        report.model_copy(update={
            "rescan_snapshot_id": rescan_snapshot.snapshot_id,
            "applied_code_version_id": None,
        }),
        current=current,
        current_code=current_code,
        rescan_elements=rescan_elements,
        expected_test_ids=plan_test_ids(repository, session_id, current),
    )
    with repository_errors():
        return repository.save_maintenance_report(session_id, report)


@router.get("/sessions/{session_id}/maintenance/{report_id}", response_model=MaintenanceReportResponse)
async def get_maintenance_report(
    session_id: str,
    report_id: str,
    request: Request,
) -> MaintenanceReportResponse:
    return require_report(get_repository(request), session_id, report_id)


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
    """Apply the tester's Ambiguity Resolver choices and build the repair proposal."""
    repository = get_repository(request)
    report = require_report(repository, session_id, report_id)
    if report.status != "clarification_required":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"Maintenance report is {report.status}; nothing to clarify.",
        )
    validate_selections(report, payload)

    current = require_version_id(repository, session_id, report.code_version_id, "playwright_code")
    current_code = code_payload(current)
    rescan_snapshot = require_snapshot(repository, session_id, report.rescan_snapshot_id)
    rescan_elements = frozen_elements(rescan_snapshot)
    bound_ids = list(dict.fromkeys(current_code.element_bindings.values()))
    clarify_recorder = ModelCallRecorder(
        repository, session_id, report.rescan_inspection_id,
        bound_ids, "maintenance_clarify", agent_role="planner",
    )
    repair_recorder = ModelCallRecorder(
        repository, session_id, report.rescan_inspection_id,
        bound_ids, "maintenance_repair", agent_role="coder",
    )
    try:
        updated = await repair_service.resolve_maintenance_clarification(
            existing_report=report,
            selections=payload.selections,
            current_code=current_code,
            rescan_elements=rescan_elements,
            rescan_url=rescan_snapshot.url,
            save_clarify_usage=clarify_recorder,
            save_repair_usage=repair_recorder,
        )
    except NotImplementedError as error:
        raise _engine_unavailable() from error
    except ModelOutputError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    except OllamaError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error

    check_engine_identity(updated, **{name: getattr(report, name) for name in _ENGINE_IDENTITY_FIELDS})
    if updated.status not in ("clarification_required", "proposal_ready"):
        raise _bad_engine_result(f"clarification cannot end as {updated.status!r}.")

    updated = finalize_proposal(
        updated.model_copy(update={
            "rescan_snapshot_id": report.rescan_snapshot_id,
            "applied_code_version_id": None,
        }),
        current=current,
        current_code=current_code,
        rescan_elements=rescan_elements,
        expected_test_ids=plan_test_ids(repository, session_id, current),
    )
    async with session_lock(session_id):
        with repository_errors():
            return repository.update_maintenance_report(
                session_id, updated, expected_status="clarification_required",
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
    """Repair gate. Approving creates a pending_review version; rerun needs its own approval."""
    repository = get_repository(request)
    async with session_lock(session_id):
        report = require_report(repository, session_id, report_id)
        if report.status != "proposal_ready":
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"Maintenance report is {report.status}; there is no repair to decide.",
            )

        if payload.decision == "reject_repair":
            rejected = report.model_copy(update={"status": "rejected"})
            with repository_errors():
                return repository.update_maintenance_report(
                    session_id, rejected, expected_status="proposal_ready", decision_note=payload.note,
                )

        if (
            report.proposed_code is None
            or report.proposed_validation is None
            or not report.proposed_validation.passed
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="The proposed repair failed server-side validation and cannot be applied.",
            )

        base = require_version_id(repository, session_id, report.code_version_id, "playwright_code")
        rescan_snapshot = require_snapshot(repository, session_id, report.rescan_snapshot_id)
        content = {**report.proposed_code.model_dump(), PLAN_LINK_KEY: base.content.get(PLAN_LINK_KEY)}
        with repository_errors():
            repaired = repository.create_artifact_version(
                session_id,
                artifact_type="playwright_code",
                inspection_id=report.rescan_inspection_id,
                snapshot_id=rescan_snapshot.snapshot_id,
                source_action="maintenance_repair",
                content=content,
                canonical_text=render_canonical_text("playwright_code", content),
                validation=report.proposed_validation,
                parent_version_id=base.version_id,
                suite_id=base.suite_id,
                # approval_status defaults to pending_review: rerun needs a second approval.
            )
            applied = report.model_copy(update={
                "status": "applied",
                "applied_code_version_id": repaired.version_id,
            })
            return repository.update_maintenance_report(
                session_id, applied, expected_status="proposal_ready", decision_note=payload.note,
            )
