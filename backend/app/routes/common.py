"""Shared helpers for Phase 2 routes: repository access, error mapping,
per-session locks, and the single approval-gate entry point.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)
"""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from weakref import WeakValueDictionary

from fastapi import HTTPException, Query, Request, status

from backend.app.persistence import (
    ApprovalGateError,
    ArtifactVersionNotFoundError,
    InspectionNotFoundError,
    MaintenanceReportNotFoundError,
    SessionNotFoundError,
    SessionRepository,
    SnapshotNotFoundError,
    SuiteRequiredError,
    TestSuiteNotFoundError,
)
from backend.app.schemas.artifacts import (
    ApprovalDecisionRequest,
    ArtifactType,
    ArtifactVersionDetail,
    CodeArtifactPayload,
    InspectionSnapshot,
)
from backend.app.schemas.model_usage import AgentRole, ModelUsage


# Stored inside code version content (not in canonical text) so revise, edit and
# execution can check against the approved plan's test IDs.
PLAN_LINK_KEY = "plan_version_id"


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
    (TestSuiteNotFoundError, "Test suite not found in this session."),
)

# Optional `?suite_id=` on every route that addresses a version by number.
# Omitted: the session's only suite is used; with several suites the server
# answers 422 instead of guessing.
SuiteQuery = Query(
    None,
    description="Test suite of the version. Required once the session has several suites.",
)


@contextmanager
def repository_errors() -> Iterator[None]:
    """Translate repository errors into HTTP errors (409 gate, 404 not found)."""
    try:
        yield
    except ApprovalGateError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(error)) from error
    except SuiteRequiredError as error:
        raise HTTPException(422, detail=str(error)) from error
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
    suite_id: str | None = None,
) -> ArtifactVersionDetail:
    require_session(repository, session_id)
    with repository_errors():
        version = repository.get_artifact_version(
            session_id, artifact_type, version_number, suite_id,
        )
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


def require_snapshot(
    repository: SessionRepository,
    session_id: str,
    snapshot_id: str | None,
) -> InspectionSnapshot:
    """Frozen evidence a version was built from; 409 if a version has none."""
    snapshot = repository.get_snapshot(session_id, snapshot_id) if snapshot_id else None
    if snapshot is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="This version has no frozen evidence snapshot. "
                   "Regenerate it from an approved test plan.",
        )
    return snapshot


def frozen_elements(snapshot: InspectionSnapshot) -> list[dict[str, object]]:
    """Element dicts (including extra discovery fields) exactly as frozen."""
    return [element.model_dump() for element in snapshot.inspection.elements]


class ModelCallRecorder:
    """`save_usage` callback that stores every model call as it happens and later
    attributes all of them (retries included) to the version they produced."""

    def __init__(
        self,
        repository: SessionRepository,
        session_id: str,
        inspection_id: str | None,
        element_ids: list[str],
        purpose: str,
        agent_role: AgentRole = "coder",
    ):
        self._repository = repository
        self._session_id = session_id
        self._inspection_id = inspection_id
        self._element_ids = list(element_ids)
        self._purpose = purpose
        self._agent_role = agent_role
        self.call_ids: list[int] = []

    def __call__(self, usage: ModelUsage) -> None:
        self.call_ids.append(
            self._repository.add_model_call(
                self._session_id,
                usage,
                self._inspection_id,
                self._element_ids,
                self._purpose,
                agent_role=self._agent_role,
            )
        )

    def link(self, version_id: str) -> int:
        return self._repository.link_model_calls_to_version(
            self._session_id, self.call_ids, version_id,
        )


def code_payload(version: ArtifactVersionDetail) -> CodeArtifactPayload:
    """The runnable POM + spec of a code version (extra keys like the plan link dropped)."""
    return CodeArtifactPayload.model_validate(version.content)


def plan_test_ids(
    repository: SessionRepository,
    session_id: str,
    code_version: ArtifactVersionDetail,
) -> list[str]:
    """Test IDs of the approved plan this code was generated from ([] if unknown)."""
    plan_id = code_version.content.get(PLAN_LINK_KEY)
    plan = (
        repository.get_artifact_version_by_id(session_id, plan_id)
        if isinstance(plan_id, str) else None
    )
    if plan is None or plan.artifact_type != "test_plan":
        return []
    return [str(case["test_id"]) for case in plan.content.get("test_cases") or []]
