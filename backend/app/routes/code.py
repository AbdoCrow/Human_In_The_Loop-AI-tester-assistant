"""Phase 2 FastAPI routes for Playwright POM code generation, revision, editing, and approval.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)

Every route here produces a new immutable `playwright_code` version that is always
`pending_review`; only `POST /code/versions/{n}/approve` can make code executable.
"""

from fastapi import APIRouter, HTTPException, Request, status

from backend.app.agents.code_graph import CodeWorkflowResult, run_code_workflow
from backend.app.model_adapter import ModelOutputError, OllamaError
from backend.app.persistence import SessionRepository
from backend.app.routes.common import (
    ModelCallRecorder,
    decide_version,
    frozen_elements,
    get_repository,
    repository_errors,
    require_snapshot,
    require_version,
    require_version_id,
    session_lock,
)
from backend.app.schemas.artifacts import (
    ApprovalDecisionRequest,
    ArtifactVersionDetail,
    CodeArtifactPayload,
    CodeEditRequest,
    CodeGenerateRequest,
    CodeReviseRequest,
    SourceAction,
    ValidationReport,
)
from backend.app.schemas.execution import ExecutionRunDetail
from backend.app.validators.assertion_auditor import audit_assertion_integrity
from backend.app.validators.code_validator import validate_generated_code
from backend.app.versioning import render_canonical_text


router = APIRouter(tags=["code"])

# Stored inside code version content (not in canonical text) so revise/edit can
# validate against the approved plan's test IDs.
PLAN_LINK_KEY = "plan_version_id"
_MAX_TRACEBACK_CHARS = 4000
_MAX_STDERR_CHARS = 2000


# Helpers

def code_payload(version: ArtifactVersionDetail) -> CodeArtifactPayload:
    return CodeArtifactPayload.model_validate(version.content)


def plan_test_ids(
    repository: SessionRepository,
    session_id: str,
    code_version: ArtifactVersionDetail,
) -> list[str]:
    plan_id = code_version.content.get(PLAN_LINK_KEY)
    plan = (
        repository.get_artifact_version_by_id(session_id, plan_id)
        if isinstance(plan_id, str) else None
    )
    if plan is None or plan.artifact_type != "test_plan":
        return []
    return [str(case["test_id"]) for case in plan.content.get("test_cases") or []]


def failure_context_from_run(run: ExecutionRunDetail) -> dict[str, object]:
    """Compact failure evidence for the Coder (no screenshots, bounded text)."""
    return {
        "run_id": run.run_id,
        "status": run.status,
        "target_url": run.target_url,
        "failed_cases": [
            {
                "test_id": case.test_id,
                "title": case.title,
                "status": case.status,
                "error_message": case.error_message,
                "traceback": (case.traceback or "")[-_MAX_TRACEBACK_CHARS:] or None,
            }
            for case in run.cases
            if case.status != "passed"
        ],
        "stderr": run.stderr[-_MAX_STDERR_CHARS:],
    }


async def run_coder(**kwargs) -> CodeWorkflowResult:
    """Run Member 1's bounded Coder -> Validator graph with HTTP error mapping."""
    try:
        result = await run_code_workflow(**kwargs)
    except ModelOutputError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    except OllamaError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    except ValueError as error:  # includes LocatorRegistryError
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error

    if result.artifact is None or result.validation is None:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail="The Coder Agent returned no code.")
    return result


async def save_code_version(
    repository: SessionRepository,
    session_id: str,
    *,
    base: ArtifactVersionDetail,
    source_action: SourceAction,
    artifact: CodeArtifactPayload,
    validation: ValidationReport,
    plan_version_id: str | None,
    parent_version_id: str | None,
    recorder: ModelCallRecorder | None = None,
) -> ArtifactVersionDetail:
    """Append a pending_review code version on the same frozen evidence as `base`."""
    content = {**artifact.model_dump(), PLAN_LINK_KEY: plan_version_id}
    # Lock only the read-head-then-write, never the (slow) model call.
    async with session_lock(session_id):
        if parent_version_id is None:
            head = repository.get_head_artifact_version(session_id, "playwright_code")
            parent_version_id = head.version_id if head else None
        with repository_errors():
            version = repository.create_artifact_version(
                session_id,
                artifact_type="playwright_code",
                inspection_id=base.inspection_id,
                snapshot_id=base.snapshot_id,
                source_action=source_action,
                content=content,
                canonical_text=render_canonical_text("playwright_code", content),
                validation=validation,
                parent_version_id=parent_version_id,
            )

    if recorder is not None:
        recorder.link(version.version_id)
    return version


# Routes

@router.post("/sessions/{session_id}/code/generate", response_model=ArtifactVersionDetail)
async def generate_code(
    session_id: str,
    payload: CodeGenerateRequest,
    request: Request,
) -> ArtifactVersionDetail:
    """Generate POM code + pytest spec from an approved test plan's frozen evidence."""
    repository = get_repository(request)
    plan = require_version_id(repository, session_id, payload.plan_version_id, "test_plan")
    if plan.approval_status != "approved":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"Test plan version {plan.version_number} is {plan.approval_status}; "
                   "approve it before generating code.",
        )

    snapshot = require_snapshot(repository, session_id, plan.snapshot_id)
    cases = list(plan.content.get("test_cases") or [])
    if not cases:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="The test plan has no approved cases.")

    evidence = plan.content.get("evidence_summary") or {}
    recorder = ModelCallRecorder(
        repository, session_id, plan.inspection_id,
        list(plan.content.get("element_ids") or []), "coder_generate",
    )
    result = await run_coder(
        mode="generate",
        target_url=snapshot.url,
        frozen_elements=frozen_elements(snapshot),
        expected_test_ids=[str(case["test_id"]) for case in cases],
        approved_cases=cases,
        confirmed_rules=[
            {"rule": rule} for rule in evidence.get("confirmed_business_rules") or []
        ],
        save_usage=recorder,
        session_id=session_id,
        inspection_id=plan.inspection_id,
    )
    return await save_code_version(
        repository,
        session_id,
        base=plan,
        source_action="ai_generated",
        artifact=result.artifact,
        validation=result.validation,
        plan_version_id=plan.version_id,
        parent_version_id=None,
        recorder=recorder,
    )


@router.post("/sessions/{session_id}/code/revise", response_model=ArtifactVersionDetail)
async def revise_code(
    session_id: str,
    payload: CodeReviseRequest,
    request: Request,
) -> ArtifactVersionDetail:
    """Revise code from tester feedback and optional failure evidence of one of its runs."""
    repository = get_repository(request)
    current = require_version_id(repository, session_id, payload.code_version_id, "playwright_code")

    failure_context = None
    if payload.execution_run_id is not None:
        run = repository.get_execution_run(session_id, payload.execution_run_id)
        if run is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Execution run not found in this session.")
        if run.code_version_id != current.version_id:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="That execution run belongs to a different code version.",
            )
        failure_context = failure_context_from_run(run)

    snapshot = require_snapshot(repository, session_id, current.snapshot_id)
    current_code = code_payload(current)
    recorder = ModelCallRecorder(
        repository, session_id, current.inspection_id,
        list(dict.fromkeys(current_code.element_bindings.values())), "coder_revise",
    )
    result = await run_coder(
        mode="revise",
        target_url=snapshot.url,
        frozen_elements=frozen_elements(snapshot),
        expected_test_ids=plan_test_ids(repository, session_id, current),
        current_code=current_code,
        feedback=payload.feedback,
        failure_context=failure_context,
        save_usage=recorder,
        session_id=session_id,
        inspection_id=current.inspection_id,
    )
    return await save_code_version(
        repository,
        session_id,
        base=current,
        source_action="feedback_revision",
        artifact=result.artifact,
        validation=result.validation,
        plan_version_id=current.content.get(PLAN_LINK_KEY),
        parent_version_id=current.version_id,
        recorder=recorder,
    )


@router.post(
    "/sessions/{session_id}/code/versions/{version_number}/edit",
    response_model=ArtifactVersionDetail,
)
async def edit_code_version(
    session_id: str,
    version_number: int,
    payload: CodeEditRequest,
    request: Request,
) -> ArtifactVersionDetail:
    """Save a tester's manual edit as a new validated, pending_review version."""
    repository = get_repository(request)
    base = require_version(repository, session_id, "playwright_code", version_number)
    snapshot = require_snapshot(repository, session_id, base.snapshot_id)
    base_code = code_payload(base)

    edited = base_code.model_copy(update={
        "page_object_code": payload.page_object_code,
        "test_spec_code": payload.test_spec_code,
        "element_bindings": payload.element_bindings or base_code.element_bindings,
        "change_summary": "Manual edit by tester.",
    })
    if render_canonical_text("playwright_code", edited.model_dump()) == base.canonical_text:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="The edit makes no changes to this version.")

    report = validate_generated_code(
        edited,
        frozen_elements(snapshot),
        plan_test_ids(repository, session_id, base),
    )
    # Human edits are the tester's call: weakened assertions are surfaced as
    # warnings for review instead of blocking approval (AI output stays strict).
    intact, findings = audit_assertion_integrity(base_code.test_spec_code, edited.test_spec_code)
    if not intact:
        report = report.model_copy(update={
            "warnings": [*report.warnings, *(f"Assertion Integrity: {item}" for item in findings)],
        })

    return await save_code_version(
        repository,
        session_id,
        base=base,
        source_action="human_edit",
        artifact=edited,
        validation=report,
        plan_version_id=base.content.get(PLAN_LINK_KEY),
        parent_version_id=base.version_id,
    )


@router.post(
    "/sessions/{session_id}/code/versions/{version_number}/approve",
    response_model=ArtifactVersionDetail,
)
async def approve_code_version(
    session_id: str,
    version_number: int,
    payload: ApprovalDecisionRequest,
    request: Request,
) -> ArtifactVersionDetail:
    """Explicit Approve-for-Execution gate, bound to this exact immutable version."""
    repository = get_repository(request)
    async with session_lock(session_id):
        version = require_version(repository, session_id, "playwright_code", version_number)
        return decide_version(repository, session_id, version, payload)
