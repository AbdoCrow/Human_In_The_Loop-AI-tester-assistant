"""Phase 2 FastAPI routes for artifact version listing, text diffs, and restoration.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)
"""

from fastapi import APIRouter, HTTPException, Query, Request, status

from backend.app.schemas.artifacts import (
    ArtifactDiffResponse,
    ArtifactType,
    ArtifactVersionDetail,
    ArtifactVersionSummary,
    ApprovalDecisionRequest,
)


router = APIRouter(tags=["versions"])


@router.get(
    "/sessions/{session_id}/artifacts/{artifact_type}/versions",
    response_model=list[ArtifactVersionSummary],
)
async def list_artifact_versions(
    session_id: str,
    artifact_type: ArtifactType,
    request: Request,
) -> list[ArtifactVersionSummary]:
    # TODO(Member 3): Return all immutable versions of `test_plan` or `playwright_code`
    # for this session ordered by version_number descending.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement version listing",
    )


@router.get(
    "/sessions/{session_id}/artifacts/{artifact_type}/versions/{version_number}",
    response_model=ArtifactVersionDetail,
)
async def get_artifact_version(
    session_id: str,
    artifact_type: ArtifactType,
    version_number: int,
    request: Request,
) -> ArtifactVersionDetail:
    # TODO(Member 3): Load the full content, validation report, and metadata for one version.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement single version fetch",
    )


@router.get(
    "/sessions/{session_id}/artifacts/{artifact_type}/diff",
    response_model=ArtifactDiffResponse,
)
async def diff_artifact_versions(
    session_id: str,
    artifact_type: ArtifactType,
    request: Request,
    from_version: int = Query(..., ge=1),
    to_version: int = Query(..., ge=1),
) -> ArtifactDiffResponse:
    # TODO(Member 3): Fetch both versions from SQLite and return `compute_artifact_diff(...)`.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement artifact text diff endpoint",
    )


@router.post(
    "/sessions/{session_id}/artifacts/{artifact_type}/versions/{version_number}/restore",
    response_model=ArtifactVersionDetail,
)
async def restore_artifact_version(
    session_id: str,
    artifact_type: ArtifactType,
    version_number: int,
    request: Request,
) -> ArtifactVersionDetail:
    # TODO(Member 3): Perform a non-destructive restore: copy content from `version_number`
    # into a new head version (`source_action="restored"`, `restored_from_version_id`,
    # `approval_status="pending_review"` so restored code must be explicitly approved again).
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement non-destructive artifact restore",
    )

@router.post(
    "/sessions/{session_id}/artifacts/{artifact_type}/versions/{version_number}/approve",
    response_model=ArtifactVersionDetail,
)
async def approve_artifact_version(
    session_id: str,
    artifact_type: ArtifactType,
    version_number: int,
    payload: ApprovalDecisionRequest,
    request: Request,
) -> ArtifactVersionDetail:
    # TODO(Member 3): Shared approval gate for any artifact type (needed so a restored
    # `test_plan` can be re-approved). For `playwright_code` it must apply the same rules
    # as POST /code/versions/{n}/approve: reject when validation failed, only
    # `pending_review` versions can be decided, and approval binds to this version_id.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO(Member 3): implement generic artifact approval gate",
    )