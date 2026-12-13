"""Phase 2 FastAPI routes for artifact version listing, text diffs, restore and approval.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)
"""

from fastapi import APIRouter, HTTPException, Query, Request, status

from backend.app.routes.common import (
    decide_version,
    get_repository,
    repository_errors,
    require_version,
    session_lock,
)
from backend.app.schemas.artifacts import (
    ApprovalDecisionRequest,
    ArtifactDiffResponse,
    ArtifactType,
    ArtifactVersionDetail,
    ArtifactVersionSummary,
)
from backend.app.versioning import (
    DEFAULT_CONTEXT_LINES,
    compute_artifact_diff,
    prepare_restored_artifact,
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
    """All immutable versions of one artifact type, newest first."""
    with repository_errors():
        return get_repository(request).list_artifact_versions(session_id, artifact_type)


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
    return require_version(get_repository(request), session_id, artifact_type, version_number)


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
    context: int = Query(
        DEFAULT_CONTEXT_LINES, ge=0, le=500,
        description="Unchanged lines shown around each change.",
    ),
    full: bool = Query(False, description="Return every line (side-by-side view)."),
) -> ArtifactDiffResponse:
    repository = get_repository(request)
    old = require_version(repository, session_id, artifact_type, from_version)
    new = require_version(repository, session_id, artifact_type, to_version)
    return compute_artifact_diff(
        artifact_type,
        old.version_number,
        old.canonical_text,
        new.version_number,
        new.canonical_text,
        context_lines=None if full else context,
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
    """Non-destructive restore: copy an old version into a new pending_review head."""
    repository = get_repository(request)
    async with session_lock(session_id):
        source = require_version(repository, session_id, artifact_type, version_number)
        head = repository.get_head_artifact_version(session_id, artifact_type)
        try:
            restored = prepare_restored_artifact(source, head)
        except ValueError as error:
            raise HTTPException(status.HTTP_409_CONFLICT, detail=str(error)) from error

        with repository_errors():
            return repository.create_artifact_version(session_id, **restored)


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
    """Shared approval gate for any artifact type (e.g. a restored test plan)."""
    repository = get_repository(request)
    async with session_lock(session_id):
        version = require_version(repository, session_id, artifact_type, version_number)
        return decide_version(repository, session_id, version, payload)