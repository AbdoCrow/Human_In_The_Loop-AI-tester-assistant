"""Shared helpers for Phase 2 routes: repository access, error mapping,
per-session locks, and the single approval-gate entry point.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)
"""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from weakref import WeakValueDictionary

from fastapi import HTTPException, Request, status

from backend.app.persistence import (
    ApprovalGateError,
    ArtifactVersionNotFoundError,
    InspectionNotFoundError,
    MaintenanceReportNotFoundError,
    SessionNotFoundError,
    SessionRepository,
    SnapshotNotFoundError,
)
from backend.app.schemas.artifacts import (
    ApprovalDecisionRequest,
    ArtifactType,
    ArtifactVersionDetail,
)


# One lock per session serialises read-head-then-write sequences
# (approve, restore, edit, generate, case approval).
session_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def session_lock(session_id: str) -> asyncio.Lock:
    return session_locks.setdefault(session_id, asyncio.Lock())


_NOT_FOUND_MESSAGES: tuple[tuple[type[LookupError], str], ...] = (
    (SessionNotFoundError, "Session not found."),
    (InspectionNotFoundError, "Inspection not found in this session."),
    (SnapshotNotFoundError, "Evidence snapshot not found in this session."),
    (ArtifactVersionNotFoundError, "Artifact version not found in this session."),
    (MaintenanceReportNotFoundError, "Maintenance report not found in this session."),
)


@contextmanager
def repository_errors() -> Iterator[None]:
    """Translate repository errors into HTTP errors (409 gate, 404 not found)."""
    try:
        yield
    except ApprovalGateError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(error)) from error
    except LookupError as error:
        for kind, message in _NOT_FOUND_MESSAGES:
            if isinstance(error, kind):
                raise HTTPException(status.HTTP_404_NOT_FOUND, detail=message) from error
        raise


def get_repository(request: Request) -> SessionRepository:
    return request.app.state.repository


def require_session(repository: SessionRepository, session_id: str) -> None:
    if not repository.session_exists(session_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Session not found.")


def require_version(
    repository: SessionRepository,
    session_id: str,
    artifact_type: ArtifactType,
    version_number: int,
) -> ArtifactVersionDetail:
    require_session(repository, session_id)
    version = repository.get_artifact_version(session_id, artifact_type, version_number)
    if version is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"{artifact_type} version {version_number} not found in this session.",
        )
    return version


def require_version_id(
    repository: SessionRepository,
    session_id: str,
    version_id: str,
    artifact_type: ArtifactType,
) -> ArtifactVersionDetail:
    require_session(repository, session_id)
    version = repository.get_artifact_version_by_id(session_id, version_id)
    if version is None or version.artifact_type != artifact_type:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"{artifact_type} version {version_id} not found in this session.",
        )
    return version


def decide_version(
    repository: SessionRepository,
    session_id: str,
    version: ArtifactVersionDetail,
    payload: ApprovalDecisionRequest,
) -> ArtifactVersionDetail:
    """The only approval-gate entry point used by every approve route."""
    with repository_errors():
        return repository.decide_artifact_version(
            session_id, version.version_id, payload.decision, payload.note,
        )