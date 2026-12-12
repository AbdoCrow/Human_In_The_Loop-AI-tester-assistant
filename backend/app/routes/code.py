"""Phase 2 FastAPI routes for Playwright POM code generation, revision, editing, and approval.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)
"""

from fastapi import APIRouter, HTTPException, Request, status

from backend.app.schemas.artifacts import (
    ApprovalDecisionRequest,
    ArtifactVersionDetail,
    CodeEditRequest,
    CodeGenerateRequest,
    CodeReviseRequest,
)


router = APIRouter(tags=["code"])


@router.post("/sessions/{session_id}/code/generate", response_model=ArtifactVersionDetail)
async def generate_code(
    session_id: str,
    payload: CodeGenerateRequest,
    request: Request,
) -> ArtifactVersionDetail:
    # TODO(Member 3): Verify session ownership and that `plan_version_id` is an approved
    # test plan, load its frozen inspection snapshot, invoke Member 1's Coder Agent +
    # 4-layer validator, save a new `playwright_code` artifact version (`pending_review`),
    # and return the full version detail including validation report.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement POST /sessions/{session_id}/code/generate",
    )


@router.post("/sessions/{session_id}/code/revise", response_model=ArtifactVersionDetail)
async def revise_code(
    session_id: str,
    payload: CodeReviseRequest,
    request: Request,
) -> ArtifactVersionDetail:
    # TODO(Member 3): Load `code_version_id` and optional `execution_run_id` failure details,
    # call Member 1's Coder Agent revision flow + validator + Assertion Integrity Auditor,
    # and persist a new `playwright_code` version with `source_action="feedback_revision"`
    # and `approval_status="pending_review"`.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement POST /sessions/{session_id}/code/revise",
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
    # TODO(Member 3): Run Member 1's validator against the manually edited POM + test spec,
    # save a new immutable version (`source_action="human_edit"`, `approval_status="pending_review"`),
    # invalidating any prior execution approval.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement manual code version editing",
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
    # TODO(Member 3): Enforce server-side approval gate: reject approval (HTTP 409/422) if
    # syntax/security/locator validation failed; bind approval timestamp strictly to this
    # immutable version_id.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement explicit code version approval gate",
    )
