import hashlib
import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, get_args
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from backend.app.schemas.artifacts import (
    SuiteSummary,
    ApprovalStatus,
    ArtifactType,
    ArtifactVersionDetail,
    ArtifactVersionSummary,
    InspectionSnapshot,
    SourceAction,
    ValidationReport,
)

from backend.app.schemas.execution import (
    ExecutionCaseResult,
    ExecutionRunDetail,
    ExecutionRunSummary,
)

from backend.app.schemas.maintenance import MaintenanceReportResponse
from backend.app.schemas.inspection import InspectionResponse
from backend.app.schemas.sessions import Session
from backend.app.schemas.model_usage import (
    AgentRole,
    ExecutionTelemetrySummary,
    ModelCallRecord,
    ModelUsage,
    ModelUsageSummary,
)


# ---------------------------------------------------------------------------
# Shared DDL for test suites and artifact versions. Used both by SCHEMA (fresh
# files) and by the v3 rebuild migration (existing files), so both paths create
# exactly the same table, constraints and trigger.
# ---------------------------------------------------------------------------

TEST_SUITES_DDL = """
-- A test suite groups the plan and code versions for one goal on one page.
-- Each suite has its own version numbering and lineage.
CREATE TABLE IF NOT EXISTS test_suites (
    suite_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    suite_key TEXT NOT NULL,
    name TEXT NOT NULL,
    testing_goal TEXT,
    url TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (session_id, suite_key)
);

CREATE TRIGGER IF NOT EXISTS trg_test_suites_immutable
BEFORE UPDATE ON test_suites
BEGIN
    SELECT RAISE(ABORT, 'test suites are immutable');
END;
"""

ARTIFACT_VERSIONS_DDL = """
-- Immutable version history for test plans and generated code, numbered per suite.
CREATE TABLE IF NOT EXISTS artifact_versions (
    version_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    suite_id TEXT NOT NULL REFERENCES test_suites(suite_id),
    inspection_id TEXT NOT NULL,
    snapshot_id TEXT REFERENCES inspection_snapshots(snapshot_id),
    artifact_type TEXT NOT NULL
        CHECK (artifact_type IN ('test_plan', 'playwright_code')),
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    parent_version_id TEXT REFERENCES artifact_versions(version_id),
    restored_from_version_id TEXT REFERENCES artifact_versions(version_id),
    source_action TEXT NOT NULL CHECK (source_action IN (
        'ai_generated', 'human_edit', 'feedback_revision',
        'maintenance_repair', 'restored'
    )),
    approval_status TEXT NOT NULL DEFAULT 'pending_review'
        CHECK (approval_status IN ('pending_review', 'approved', 'rejected')),
    approved_at TEXT,
    approval_note TEXT,
    created_at TEXT NOT NULL,
    content TEXT NOT NULL,
    canonical_text TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    validation TEXT,
    UNIQUE (session_id, artifact_type, suite_id, version_number)
);
"""

ARTIFACT_VERSIONS_TRIGGER_DDL = """
-- Only the one-time approval decision may change, and only while pending.
CREATE TRIGGER IF NOT EXISTS trg_artifact_versions_immutable
BEFORE UPDATE ON artifact_versions
WHEN OLD.approval_status != 'pending_review'
    OR NEW.version_id IS NOT OLD.version_id
    OR NEW.session_id IS NOT OLD.session_id
    OR NEW.suite_id IS NOT OLD.suite_id
    OR NEW.inspection_id IS NOT OLD.inspection_id
    OR NEW.snapshot_id IS NOT OLD.snapshot_id
    OR NEW.artifact_type IS NOT OLD.artifact_type
    OR NEW.version_number IS NOT OLD.version_number
    OR NEW.parent_version_id IS NOT OLD.parent_version_id
    OR NEW.restored_from_version_id IS NOT OLD.restored_from_version_id
    OR NEW.source_action IS NOT OLD.source_action
    OR NEW.created_at IS NOT OLD.created_at
    OR NEW.content IS NOT OLD.content
    OR NEW.canonical_text IS NOT OLD.canonical_text
    OR NEW.content_sha256 IS NOT OLD.content_sha256
    OR NEW.validation IS NOT OLD.validation
BEGIN
    SELECT RAISE(ABORT, 'artifact versions are immutable once decided');
END;
"""

# Columns copied when rebuilding a v2 artifact_versions table (everything but suite_id).
_ARTIFACT_VERSION_V2_COLUMNS = (
    "version_id, session_id, inspection_id, snapshot_id, artifact_type, version_number, "
    "parent_version_id, restored_from_version_id, source_action, approval_status, "
    "approved_at, approval_note, created_at, content, canonical_text, content_sha256, validation"
)

DEFAULT_SUITE_KEY = "default"
DEFAULT_SUITE_NAME = "Default suite"


SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    active_inspection_id TEXT,
    testing_goal TEXT,
    selected_element_ids TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS inspections (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    inspection_id TEXT NOT NULL UNIQUE,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    inspected_at TEXT NOT NULL,
    data TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_inspections_session
    ON inspections(session_id, seq);

CREATE TABLE IF NOT EXISTS assistant_messages (
    message_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    data TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_session
    ON assistant_messages(session_id, message_id);

CREATE TABLE IF NOT EXISTS model_calls (
    call_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    inspection_id TEXT,
    element_ids TEXT NOT NULL DEFAULT '[]',
    purpose TEXT,
    created_at TEXT NOT NULL,
    model TEXT NOT NULL,
    provider TEXT,
    setup TEXT,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    total_tokens INTEGER,
    tokens_estimated INTEGER NOT NULL DEFAULT 0,
    response_time_ms REAL NOT NULL,
    reused INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_model_calls_session
    ON model_calls(session_id, call_id);

CREATE TABLE IF NOT EXISTS assistant_workflows (
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    inspection_id TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (session_id, inspection_id)
);


-- Frozen copy of an inspection at the moment it became evidence for a plan or
-- code version. Preview scrolling / re-inspection mutates `inspections`, never this.
CREATE TABLE IF NOT EXISTS inspection_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    source_inspection_id TEXT NOT NULL,
    url TEXT NOT NULL,
    created_at TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    data TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_snapshots_session
    ON inspection_snapshots(session_id, created_at);

CREATE TRIGGER IF NOT EXISTS trg_inspection_snapshots_immutable
BEFORE UPDATE ON inspection_snapshots
BEGIN
    SELECT RAISE(ABORT, 'inspection snapshots are immutable');
END;

"""
    + TEST_SUITES_DDL
    + ARTIFACT_VERSIONS_DDL
    + ARTIFACT_VERSIONS_TRIGGER_DDL
    + """
-- One isolated pytest run of an approved code version. Append-only.
CREATE TABLE IF NOT EXISTS execution_runs (
    run_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    code_version_id TEXT NOT NULL REFERENCES artifact_versions(version_id),
    target_url TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('passed', 'failed', 'error', 'timeout')),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    -- Browser/test time only; model time lives in model_calls.response_time_ms.
    execution_duration_ms REAL NOT NULL CHECK (execution_duration_ms >= 0),
    passed_count INTEGER NOT NULL DEFAULT 0 CHECK (passed_count >= 0),
    failed_count INTEGER NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
    total_count INTEGER NOT NULL DEFAULT 0 CHECK (total_count >= 0),
    stdout TEXT NOT NULL DEFAULT '',
    stderr TEXT NOT NULL DEFAULT '',
    blocked_origins TEXT NOT NULL DEFAULT '[]'
);

CREATE INDEX IF NOT EXISTS idx_execution_runs_session
    ON execution_runs(session_id, started_at);

CREATE INDEX IF NOT EXISTS idx_execution_runs_version
    ON execution_runs(code_version_id);

CREATE TRIGGER IF NOT EXISTS trg_execution_runs_append_only
BEFORE UPDATE ON execution_runs
BEGIN
    SELECT RAISE(ABORT, 'execution runs are append-only');
END;

CREATE TABLE IF NOT EXISTS execution_case_results (
    result_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES execution_runs(run_id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    test_id TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('passed', 'failed', 'error', 'skipped')),
    duration_ms REAL NOT NULL CHECK (duration_ms >= 0),
    error_message TEXT,
    traceback TEXT,
    screenshot_base64 TEXT,
    UNIQUE (run_id, position)
);

CREATE TRIGGER IF NOT EXISTS trg_execution_case_results_append_only
BEFORE UPDATE ON execution_case_results
BEGIN
    SELECT RAISE(ABORT, 'execution case results are append-only');
END;

-- Rescan comparison evidence, clarifications and the proposed repair.
CREATE TABLE IF NOT EXISTS maintenance_reports (
    report_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    baseline_snapshot_id TEXT NOT NULL REFERENCES inspection_snapshots(snapshot_id),
    rescan_inspection_id TEXT NOT NULL,
    code_version_id TEXT NOT NULL REFERENCES artifact_versions(version_id),
    status TEXT NOT NULL CHECK (status IN (
        'clean', 'clarification_required', 'proposal_ready', 'applied', 'rejected'
    )),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data TEXT NOT NULL,
    applied_code_version_id TEXT REFERENCES artifact_versions(version_id),
    decided_at TEXT,
    decision_note TEXT
);

CREATE INDEX IF NOT EXISTS idx_maintenance_reports_session
    ON maintenance_reports(session_id, created_at);

-- Open reports can progress; final ones (clean/applied/rejected) are frozen,
-- and a report's identity and evidence links can never change.
CREATE TRIGGER IF NOT EXISTS trg_maintenance_reports_final
BEFORE UPDATE ON maintenance_reports
WHEN OLD.status IN ('clean', 'applied', 'rejected')
    OR NEW.report_id IS NOT OLD.report_id
    OR NEW.session_id IS NOT OLD.session_id
    OR NEW.baseline_snapshot_id IS NOT OLD.baseline_snapshot_id
    OR NEW.rescan_inspection_id IS NOT OLD.rescan_inspection_id
    OR NEW.code_version_id IS NOT OLD.code_version_id
    OR NEW.created_at IS NOT OLD.created_at
BEGIN
    SELECT RAISE(ABORT, 'maintenance report is final or its identity cannot change');
END;
"""
)


# Bumped whenever the schema changes; stored in `PRAGMA user_version`.
SCHEMA_VERSION = 3

# Columns added to Phase 1 `model_calls` tables. Applied by `_migrate()` on every
# startup so fresh and existing database files converge on the same shape.
MODEL_CALLS_PHASE2_COLUMNS: tuple[tuple[str, str], ...] = (
    ("agent_role", "TEXT"),
    ("artifact_version_id", "TEXT"),
)

class SessionNotFoundError(LookupError):
    pass


class InspectionNotFoundError(LookupError):
    pass


class SnapshotNotFoundError(LookupError):
    pass


class ArtifactVersionNotFoundError(LookupError):
    pass

class MaintenanceReportNotFoundError(LookupError):
    pass


class ApprovalGateError(ValueError):
    """A version cannot be created or decided in the requested approval state."""


class TestSuiteNotFoundError(LookupError):
    __test__ = False  # not a pytest test class


class SuiteRequiredError(ValueError):
    """The session has several test suites, so a version number alone is ambiguous."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

def _usage_filter(session_id: str, inspection_id: str | None) -> tuple[str, list[str]]:
    condition = "session_id = ?"
    params = [session_id]

    if inspection_id is not None:
        condition += " AND inspection_id = ?"
        params.append(inspection_id)

    return condition, params


# Shared aggregation for the overall and per-role model summaries. Reused (cached)
# answers are counted but excluded from token totals and latency/token averages.
_USAGE_SUMMARY_COLUMNS = """
    COUNT(*),
    COALESCE(SUM(reused), 0),
    SUM(CASE WHEN reused = 0 THEN total_tokens END),
    COALESCE(MAX(CASE WHEN reused = 0 THEN tokens_estimated END), 0),
    AVG(CASE WHEN reused = 0 THEN response_time_ms END),
    AVG(CASE WHEN reused = 0 THEN total_tokens END)
"""

UNASSIGNED_AGENT_ROLE = "unassigned"


def _usage_summary_from_row(row: tuple) -> ModelUsageSummary:
    call_count, reused_count, total_tokens, estimated, average_time, average_tokens = row
    return ModelUsageSummary(
        call_count=call_count,
        fresh_call_count=call_count - reused_count,
        reused_call_count=reused_count,
        total_tokens=total_tokens,
        tokens_estimated=bool(estimated),
        average_response_time_ms=average_time,
        average_total_tokens=average_tokens,
    )


def suite_key(url: str | None, testing_goal: str | None) -> str:
    """Identity of a test suite: the page plus the goal, ignoring cosmetic differences."""
    clean_url = ""
    if url:
        parts = urlsplit(url.strip())
        clean_url = urlunsplit((
            parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), parts.query, "",
        ))
    clean_goal = " ".join((testing_goal or "").split()).casefold()
    return _sha256(f"{clean_url}\n{clean_goal}")


def _suite_name(testing_goal: str | None) -> str:
    goal = " ".join((testing_goal or "").split())
    if not goal:
        return "Untitled suite"
    return goal if len(goal) <= 80 else goal[:77] + "..."


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical_json(value: object) -> str:
    # Stable key order so identical content always hashes identically.
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _parse_datetime(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


_SNAPSHOT_COLUMNS = """
    snapshot_id, session_id, source_inspection_id, url,
    created_at, content_sha256, data
"""

_VERSION_SUMMARY_COLUMNS = """
    version_id, session_id, inspection_id, snapshot_id, artifact_type,
    version_number, parent_version_id, restored_from_version_id,
    source_action, approval_status, approved_at, created_at, suite_id
"""

_VERSION_DETAIL_COLUMNS = _VERSION_SUMMARY_COLUMNS + ", content, canonical_text, validation"


def _snapshot_from_row(row: tuple) -> InspectionSnapshot:
    return InspectionSnapshot(
        snapshot_id=row[0],
        session_id=row[1],
        source_inspection_id=row[2],
        url=row[3],
        created_at=datetime.fromisoformat(row[4]),
        content_sha256=row[5],
        inspection=InspectionResponse.model_validate_json(row[6]),
    )


def _version_summary_fields(row: tuple) -> dict[str, object]:
    return {
        "version_id": row[0],
        "session_id": row[1],
        "inspection_id": row[2],
        "snapshot_id": row[3],
        "artifact_type": row[4],
        "version_number": row[5],
        "parent_version_id": row[6],
        "restored_from_version_id": row[7],
        "source_action": row[8],
        "approval_status": row[9],
        "approved_at": _parse_datetime(row[10]),
        "created_at": datetime.fromisoformat(row[11]),
        "suite_id": row[12],
    }


def _version_summary_from_row(row: tuple) -> ArtifactVersionSummary:
    return ArtifactVersionSummary(**_version_summary_fields(row))


def _version_detail_from_row(row: tuple) -> ArtifactVersionDetail:
    return ArtifactVersionDetail(
        **_version_summary_fields(row),
        content=json.loads(row[13]),
        canonical_text=row[14],
        validation=ValidationReport.model_validate_json(row[15]) if row[15] else None,
    )

_RUN_SUMMARY_COLUMNS = """
    run_id, session_id, code_version_id, target_url, status, started_at,
    finished_at, execution_duration_ms, passed_count, failed_count, total_count
"""

_RUN_DETAIL_COLUMNS = _RUN_SUMMARY_COLUMNS + ", stdout, stderr, blocked_origins"


def _run_summary_fields(row: tuple) -> dict[str, object]:
    return {
        "run_id": row[0],
        "session_id": row[1],
        "code_version_id": row[2],
        "target_url": row[3],
        "status": row[4],
        "started_at": datetime.fromisoformat(row[5]),
        "finished_at": _parse_datetime(row[6]),
        "execution_duration_ms": row[7],
        "passed_count": row[8],
        "failed_count": row[9],
        "total_count": row[10],
    }


# Fields of a maintenance report that identify it and its evidence; never change.
_REPORT_IDENTITY_FIELDS = (
    "report_id",
    "session_id",
    "baseline_snapshot_id",
    "rescan_inspection_id",
    "rescan_snapshot_id",
    "code_version_id",
    "created_at",
)

class SessionRepository:
    """Saves and loads sessions, inspections, tester scope and messages in SQLite."""

    def __init__(self, database_path: Path):
        database_path = Path(database_path)
        database_path.parent.mkdir(parents=True, exist_ok=True)

        # FastAPI may call us from different threads, so one shared connection
        # is protected with a lock instead of being tied to its creating thread.
        self._lock = threading.Lock()
        self._connection = sqlite3.connect(database_path, check_same_thread=False)
        try:
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._connection.executescript(SCHEMA)
            self._migrate()
        except Exception:
            # Never leave the file locked behind a half-opened repository.
            self._connection.close()
            raise
    
    def _migrate(self) -> None:
        """Bring Phase 1 database files up to the current schema without data loss."""
        with self._transaction() as connection:
            existing = {
                row[1] for row in connection.execute("PRAGMA table_info(model_calls)")
            }
            for column, column_type in MODEL_CALLS_PHASE2_COLUMNS:
                if column not in existing:
                    # Names come from the constant above, never from user input.
                    connection.execute(
                        f"ALTER TABLE model_calls ADD COLUMN {column} {column_type}"
                    )

            # Created here, not in SCHEMA: on an old file the column does not
            # exist yet when SCHEMA runs.
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_model_calls_role
                    ON model_calls(session_id, agent_role)
                """
            )

        # Raises (and rolls back) on failure, so the version below is only
        # stamped once every step has succeeded.
        self._migrate_artifact_versions_to_suites()
        with self._transaction() as connection:
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _migrate_artifact_versions_to_suites(self) -> None:
        """v2 -> v3: rebuild artifact_versions with suite_id and per-suite numbering.

        SQLite cannot change a UNIQUE constraint in place, so this follows SQLite's
        documented rebuild procedure in one transaction: create the new table, copy
        every row (assigning each session's existing versions to one default suite),
        drop the old table, rename, recreate the trigger, then verify all foreign keys.
        Any failure rolls the whole rebuild back.
        """
        with self._lock:
            columns = {row[1] for row in self._connection.execute("PRAGMA table_info(artifact_versions)")}
            if "suite_id" in columns:
                return

            connection = self._connection
            # Must be changed outside a transaction; runs and reports keep pointing
            # at the same version IDs, which foreign_key_check confirms below.
            connection.execute("PRAGMA foreign_keys = OFF")
            try:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    now = _now()
                    sessions = [
                        row[0] for row in connection.execute(
                            "SELECT DISTINCT session_id FROM artifact_versions ORDER BY session_id"
                        )
                    ]
                    for session_id in sessions:
                        connection.execute(
                            """
                            INSERT OR IGNORE INTO test_suites
                                (suite_id, session_id, suite_key, name, testing_goal, url, created_at)
                            VALUES (?, ?, ?, ?, NULL, NULL, ?)
                            """,
                            (uuid4().hex, session_id, DEFAULT_SUITE_KEY, DEFAULT_SUITE_NAME, now),
                        )

                    connection.execute(ARTIFACT_VERSIONS_DDL.replace(
                        "CREATE TABLE IF NOT EXISTS artifact_versions (",
                        "CREATE TABLE artifact_versions_v3 (",
                    ))
                    connection.execute(
                        f"""
                        INSERT INTO artifact_versions_v3 (suite_id, {_ARTIFACT_VERSION_V2_COLUMNS})
                        SELECT suites.suite_id, {", ".join(
                            "versions." + c.strip() for c in _ARTIFACT_VERSION_V2_COLUMNS.split(",")
                        )}
                        FROM artifact_versions AS versions
                        JOIN test_suites AS suites
                            ON suites.session_id = versions.session_id
                           AND suites.suite_key = ?
                        ORDER BY versions.rowid
                        """,
                        (DEFAULT_SUITE_KEY,),
                    )
                    copied = connection.execute("SELECT COUNT(*) FROM artifact_versions_v3").fetchone()[0]
                    original = connection.execute("SELECT COUNT(*) FROM artifact_versions").fetchone()[0]
                    if copied != original:
                        raise sqlite3.DatabaseError(
                            f"Suite migration copied {copied} of {original} artifact versions."
                        )

                    connection.execute("DROP TABLE artifact_versions")
                    connection.execute("ALTER TABLE artifact_versions_v3 RENAME TO artifact_versions")
                    connection.execute(ARTIFACT_VERSIONS_TRIGGER_DDL)

                    problems = connection.execute("PRAGMA foreign_key_check").fetchall()
                    if problems:
                        raise sqlite3.IntegrityError(f"Suite migration broke foreign keys: {problems[:5]}")

                    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                    connection.execute("COMMIT")
                except Exception:
                    connection.execute("ROLLBACK")
                    raise
            finally:
                connection.execute("PRAGMA foreign_keys = ON")

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._connection
                self._connection.commit()
            except Exception:
                self._connection.rollback()
                raise

    def _require_session(self, connection: sqlite3.Connection, session_id: str) -> None:
        row = connection.execute(
            "SELECT 1 FROM sessions WHERE session_id = ?", (session_id,),
        ).fetchone()

        if row is None:
            raise SessionNotFoundError(session_id)

    def create_session(self, session_id: str) -> None:
        with self._transaction() as connection:
            connection.execute(
                "INSERT INTO sessions (session_id, created_at) VALUES (?, ?)",
                (session_id, _now()),
            )

    def session_exists(self, session_id: str) -> bool:
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT 1 FROM sessions WHERE session_id = ?", (session_id,),
            ).fetchone()

        return row is not None

    def get_session(self, session_id: str) -> Session | None:
        with self._transaction() as connection:
            session_row = connection.execute(
                """
                SELECT active_inspection_id, testing_goal, selected_element_ids
                FROM sessions WHERE session_id = ?
                """,
                (session_id,),
            ).fetchone()

            if session_row is None:
                return None

            inspection_rows = connection.execute(
                "SELECT data FROM inspections WHERE session_id = ? ORDER BY seq DESC",
                (session_id,),
            ).fetchall()
            message_rows = connection.execute(
                """
                SELECT data FROM assistant_messages
                WHERE session_id = ? ORDER BY message_id
                """,
                (session_id,),
            ).fetchall()

        active_inspection_id, testing_goal, selected_ids = session_row

        return Session(
            session_id=session_id,
            inspections=[
                InspectionResponse.model_validate_json(row[0]) for row in inspection_rows
            ],
            inspection_id=active_inspection_id,
            selected_element_ids=json.loads(selected_ids),
            testing_goal=testing_goal,
            assistant_messages=[json.loads(row[0]) for row in message_rows],
        )

    def save_session(self, session: Session) -> None:
        """Write a session's scope and inspections back to the database."""
        with self._transaction() as connection:
            self._require_session(connection, session.session_id)
            connection.execute(
                """
                UPDATE sessions
                SET active_inspection_id = ?, selected_element_ids = ?, testing_goal = ?
                WHERE session_id = ?
                """,
                (
                    session.inspection_id,
                    json.dumps(session.selected_element_ids),
                    session.testing_goal,
                    session.session_id,
                ),
            )

            # Insert oldest first so newer captures have higher sequence numbers.
            for inspection in reversed(session.inspections):
                connection.execute(
                    """
                    INSERT INTO inspections
                        (inspection_id, session_id, url, inspected_at, data)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(inspection_id) DO UPDATE SET
                        url = excluded.url,
                        inspected_at = excluded.inspected_at,
                        data = excluded.data
                    WHERE inspections.session_id = excluded.session_id
                        AND inspections.data != excluded.data
                    """,
                    (
                        inspection.inspection_id,
                        session.session_id,
                        inspection.url,
                        inspection.inspected_at.isoformat(),
                        inspection.model_dump_json(),
                    ),
                )

    def add_inspection(self, session_id: str, inspection: InspectionResponse) -> None:
        with self._transaction() as connection:
            self._require_session(connection, session_id)
            connection.execute(
                """
                INSERT INTO inspections (inspection_id, session_id, url, inspected_at, data)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    inspection.inspection_id,
                    session_id,
                    inspection.url,
                    inspection.inspected_at.isoformat(),
                    inspection.model_dump_json(),
                ),
            )

    def replace_inspection(self, session_id: str, inspection: InspectionResponse) -> None:
        with self._transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE inspections
                SET url = ?, inspected_at = ?, data = ?
                WHERE inspection_id = ? AND session_id = ?
                """,
                (
                    inspection.url,
                    inspection.inspected_at.isoformat(),
                    inspection.model_dump_json(),
                    inspection.inspection_id,
                    session_id,
                ),
            )

            if cursor.rowcount == 0:
                raise InspectionNotFoundError(inspection.inspection_id)

    def update_session_state(
        self,
        session_id: str,
        inspection_id: str | None,
        selected_element_ids: list[str],
        testing_goal: str | None,
    ) -> None:
        with self._transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE sessions
                SET active_inspection_id = ?, selected_element_ids = ?, testing_goal = ?
                WHERE session_id = ?
                """,
                (
                    inspection_id,
                    json.dumps(selected_element_ids),
                    testing_goal,
                    session_id,
                ),
            )

            if cursor.rowcount == 0:
                raise SessionNotFoundError(session_id)

    def add_message(self, session_id: str, message: dict[str, object] | str) -> None:
        with self._transaction() as connection:
            self._require_session(connection, session_id)
            connection.execute(
                """
                INSERT INTO assistant_messages (session_id, created_at, data)
                VALUES (?, ?, ?)
                """,
                (session_id, _now(), json.dumps(message)),
            )

    def get_workflow(self, session_id: str, inspection_id: str) -> dict | None:
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT data FROM assistant_workflows WHERE session_id = ? AND inspection_id = ?",
                (session_id, inspection_id),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def save_workflow(self, session_id: str, inspection_id: str, data: dict) -> None:
        with self._transaction() as connection:
            connection.execute(
                """
                INSERT INTO assistant_workflows (session_id, inspection_id, data)
                VALUES (?, ?, ?)
                ON CONFLICT(session_id, inspection_id) DO UPDATE SET data = excluded.data
                """,
                (session_id, inspection_id, json.dumps(data)),
            )

    def add_model_call(
        self,
        session_id: str,
        usage: ModelUsage,
        inspection_id: str | None = None,
        element_ids: list[str] | None = None,
        purpose: str | None = None,
        *,
        agent_role: AgentRole | None = None,
        artifact_version_id: str | None = None,
    ) -> int:
        if agent_role is not None and agent_role not in get_args(AgentRole):
            raise ValueError(f"Unknown agent role: {agent_role!r}")

        with self._transaction() as connection:
            self._require_session(connection, session_id)
            if artifact_version_id is not None:
                self._require_version_link(connection, session_id, artifact_version_id)

            cursor = connection.execute(
                """
                INSERT INTO model_calls (
                    session_id, inspection_id, element_ids, purpose, created_at,
                    model, provider, setup, prompt_tokens, completion_tokens,
                    total_tokens, tokens_estimated, response_time_ms, reused,
                    agent_role, artifact_version_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    inspection_id,
                    json.dumps(element_ids or []),
                    purpose,
                    _now(),
                    usage.model,
                    usage.provider,
                    usage.setup,
                    usage.prompt_tokens,
                    usage.completion_tokens,
                    usage.total_tokens,
                    int(usage.tokens_estimated),
                    usage.response_time_ms,
                    int(usage.reused),
                    agent_role,
                    artifact_version_id,
                ),
            )
            return cursor.lastrowid

    def list_model_calls(
        self,
        session_id: str,
        inspection_id: str | None = None,
    ) -> list[ModelCallRecord]:
        condition, params = _usage_filter(session_id, inspection_id)

        with self._transaction() as connection:
            rows = connection.execute(
                f"""
                SELECT call_id, session_id, inspection_id, element_ids, purpose,
                       created_at, model, provider, setup, prompt_tokens,
                       completion_tokens, total_tokens, tokens_estimated,
                       response_time_ms, reused, agent_role, artifact_version_id
                FROM model_calls WHERE {condition} ORDER BY call_id
                """,
                params,
            ).fetchall()

        return [
            ModelCallRecord(
                call_id=row[0],
                session_id=row[1],
                inspection_id=row[2],
                element_ids=json.loads(row[3]),
                purpose=row[4],
                created_at=datetime.fromisoformat(row[5]),
                model=row[6],
                provider=row[7],
                setup=row[8],
                prompt_tokens=row[9],
                completion_tokens=row[10],
                total_tokens=row[11],
                tokens_estimated=bool(row[12]),
                response_time_ms=row[13],
                reused=bool(row[14]),
                agent_role=row[15],
                artifact_version_id=row[16],
            )
            for row in rows
        ]

    def link_model_calls_to_version(
        self,
        session_id: str,
        call_ids: list[int],
        version_id: str,
    ) -> int:
        """Attribute already-recorded calls to the version they produced (set once)."""
        if not call_ids:
            return 0

        placeholders = ", ".join("?" for _ in call_ids)
        with self._transaction() as connection:
            self._require_version_link(connection, session_id, version_id)
            cursor = connection.execute(
                f"""
                UPDATE model_calls SET artifact_version_id = ?
                WHERE session_id = ? AND artifact_version_id IS NULL
                  AND call_id IN ({placeholders})
                """,
                (version_id, session_id, *call_ids),
            )
            return cursor.rowcount

    def get_usage_summary(
        self,
        session_id: str,
        inspection_id: str | None = None,
    ) -> ModelUsageSummary:
        condition, params = _usage_filter(session_id, inspection_id)

        with self._transaction() as connection:
            row = connection.execute(
                f"SELECT {_USAGE_SUMMARY_COLUMNS} FROM model_calls WHERE {condition}",
                params,
            ).fetchone()

        return _usage_summary_from_row(row)

    def get_usage_summary_by_agent_role(
        self,
        session_id: str,
        inspection_id: str | None = None,
    ) -> dict[str, ModelUsageSummary]:
        """Model usage per agent role; calls recorded before Phase 2 are "unassigned"."""
        condition, params = _usage_filter(session_id, inspection_id)

        with self._transaction() as connection:
            rows = connection.execute(
                f"""
                SELECT COALESCE(agent_role, '{UNASSIGNED_AGENT_ROLE}') AS role, {_USAGE_SUMMARY_COLUMNS}
                FROM model_calls WHERE {condition}
                GROUP BY role ORDER BY role
                """,
                params,
            ).fetchall()

        return {row[0]: _usage_summary_from_row(row[1:]) for row in rows}

    def get_execution_telemetry(
        self,
        session_id: str,
        inspection_id: str | None = None,
    ) -> ExecutionTelemetrySummary:
        """Browser/test execution timing only, read from execution_runs (never model_calls).

        With `inspection_id`, only runs of code versions built on that inspection count.
        """
        condition = "runs.session_id = ?"
        params: list[str] = [session_id]
        if inspection_id is not None:
            condition += " AND versions.inspection_id = ?"
            params.append(inspection_id)

        with self._transaction() as connection:
            row = connection.execute(
                f"""
                SELECT COUNT(*),
                       COALESCE(SUM(runs.status = 'passed'), 0),
                       COALESCE(SUM(runs.status = 'failed'), 0),
                       COALESCE(SUM(runs.status = 'error'), 0),
                       COALESCE(SUM(runs.status = 'timeout'), 0),
                       COALESCE(SUM(runs.total_count), 0),
                       COALESCE(SUM(runs.execution_duration_ms), 0),
                       AVG(runs.execution_duration_ms),
                       MAX(runs.execution_duration_ms)
                FROM execution_runs AS runs
                JOIN artifact_versions AS versions ON versions.version_id = runs.code_version_id
                WHERE {condition}
                """,
                params,
            ).fetchone()

        return ExecutionTelemetrySummary(
            run_count=row[0],
            passed_run_count=row[1],
            failed_run_count=row[2],
            error_run_count=row[3],
            timeout_run_count=row[4],
            total_case_count=row[5],
            total_execution_duration_ms=row[6],
            average_execution_duration_ms=row[7],
            max_execution_duration_ms=row[8],
        )


    # Phase 2: frozen inspection snapshots
    def freeze_snapshot(self, session_id: str, inspection_id: str) -> InspectionSnapshot:
        """Freeze the inspection's current data; reuse an identical earlier snapshot."""
        with self._transaction() as connection:
            self._require_session(connection, session_id)
            row = connection.execute(
                "SELECT url, data FROM inspections WHERE inspection_id = ? AND session_id = ?",
                (inspection_id, session_id),
            ).fetchone()

            if row is None:
                raise InspectionNotFoundError(inspection_id)

            url, data = row
            digest = _sha256(data)
            existing = connection.execute(
                f"""
                SELECT {_SNAPSHOT_COLUMNS} FROM inspection_snapshots
                WHERE session_id = ? AND source_inspection_id = ? AND content_sha256 = ?
                ORDER BY created_at LIMIT 1
                """,
                (session_id, inspection_id, digest),
            ).fetchone()

            if existing is not None:
                return _snapshot_from_row(existing)

            snapshot_id = uuid4().hex
            created_at = _now()
            connection.execute(
                f"""
                INSERT INTO inspection_snapshots ({_SNAPSHOT_COLUMNS})
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (snapshot_id, session_id, inspection_id, url, created_at, digest, data),
            )

        return _snapshot_from_row(
            (snapshot_id, session_id, inspection_id, url, created_at, digest, data)
        )

    def get_snapshot(self, session_id: str, snapshot_id: str) -> InspectionSnapshot | None:
        with self._transaction() as connection:
            row = connection.execute(
                f"""
                SELECT {_SNAPSHOT_COLUMNS} FROM inspection_snapshots
                WHERE snapshot_id = ? AND session_id = ?
                """,
                (snapshot_id, session_id),
            ).fetchone()

        return _snapshot_from_row(row) if row else None

    # immutable artifact versions
    # -- test suites ---------------------------------------------------------

    def get_or_create_test_suite(
        self,
        session_id: str,
        *,
        url: str | None,
        testing_goal: str | None,
    ) -> SuiteSummary:
        """The suite for this goal on this page; created the first time it is approved."""
        key = suite_key(url, testing_goal)
        with self._transaction() as connection:
            self._require_session(connection, session_id)
            connection.execute(
                """
                INSERT OR IGNORE INTO test_suites
                    (suite_id, session_id, suite_key, name, testing_goal, url, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (uuid4().hex, session_id, key, _suite_name(testing_goal), testing_goal, url, _now()),
            )
            suite_id = connection.execute(
                "SELECT suite_id FROM test_suites WHERE session_id = ? AND suite_key = ?",
                (session_id, key),
            ).fetchone()[0]

        return self.get_test_suite(session_id, suite_id)

    def _default_suite_id(self, connection: sqlite3.Connection, session_id: str) -> str:
        connection.execute(
            """
            INSERT OR IGNORE INTO test_suites
                (suite_id, session_id, suite_key, name, testing_goal, url, created_at)
            VALUES (?, ?, ?, ?, NULL, NULL, ?)
            """,
            (uuid4().hex, session_id, DEFAULT_SUITE_KEY, DEFAULT_SUITE_NAME, _now()),
        )
        return connection.execute(
            "SELECT suite_id FROM test_suites WHERE session_id = ? AND suite_key = ?",
            (session_id, DEFAULT_SUITE_KEY),
        ).fetchone()[0]

    _SUITE_SUMMARY_SQL = """
        SELECT suites.suite_id, suites.session_id, suites.name, suites.testing_goal,
               suites.url, suites.created_at,
               MAX(CASE WHEN versions.artifact_type = 'test_plan'
                        THEN versions.version_number END),
               MAX(CASE WHEN versions.artifact_type = 'playwright_code'
                        THEN versions.version_number END),
               COUNT(versions.version_id)
        FROM test_suites AS suites
        LEFT JOIN artifact_versions AS versions ON versions.suite_id = suites.suite_id
        WHERE suites.session_id = ?
    """

    @staticmethod
    def _suite_from_row(row: tuple) -> SuiteSummary:
        return SuiteSummary(
            suite_id=row[0],
            session_id=row[1],
            name=row[2],
            testing_goal=row[3],
            url=row[4],
            created_at=datetime.fromisoformat(row[5]),
            latest_plan_version=row[6],
            latest_code_version=row[7],
            version_count=row[8],
        )

    def list_test_suites(self, session_id: str) -> list[SuiteSummary]:
        """Suites of a session, oldest first, with their latest plan and code numbers."""
        with self._transaction() as connection:
            self._require_session(connection, session_id)
            rows = connection.execute(
                self._SUITE_SUMMARY_SQL
                + " GROUP BY suites.suite_id ORDER BY suites.created_at, suites.rowid",
                (session_id,),
            ).fetchall()

        return [self._suite_from_row(row) for row in rows]

    def get_test_suite(self, session_id: str, suite_id: str) -> SuiteSummary:
        with self._transaction() as connection:
            row = connection.execute(
                self._SUITE_SUMMARY_SQL + " AND suites.suite_id = ? GROUP BY suites.suite_id",
                (session_id, suite_id),
            ).fetchone()

        if row is None:
            raise TestSuiteNotFoundError(suite_id)
        return self._suite_from_row(row)

    def _resolve_suite_id(
        self,
        connection: sqlite3.Connection,
        session_id: str,
        suite_id: str | None,
    ) -> str | None:
        """Validate an explicit suite, or pick the session's only suite.

        Returns None when the session has no suites yet. Raises SuiteRequiredError
        when several suites exist: a version number alone would be ambiguous.
        """
        if suite_id is not None:
            row = connection.execute(
                "SELECT 1 FROM test_suites WHERE suite_id = ? AND session_id = ?",
                (suite_id, session_id),
            ).fetchone()
            if row is None:
                raise TestSuiteNotFoundError(suite_id)
            return suite_id

        suites = connection.execute(
            "SELECT suite_id FROM test_suites WHERE session_id = ? LIMIT 2",
            (session_id,),
        ).fetchall()
        if len(suites) > 1:
            raise SuiteRequiredError(
                "This session has several test suites; pass suite_id to choose one."
            )
        return suites[0][0] if suites else None

    # -- artifact versions ---------------------------------------------------

    def _require_version_link(
        self,
        connection: sqlite3.Connection,
        session_id: str,
        version_id: str,
        artifact_type: ArtifactType | None = None,
        suite_id: str | None = None,
    ) -> str:
        """Check a linked version belongs to this session (and type/suite); return its suite."""
        row = connection.execute(
            """
            SELECT artifact_type, suite_id FROM artifact_versions
            WHERE version_id = ? AND session_id = ?
            """,
            (version_id, session_id),
        ).fetchone()

        if (
            row is None
            or (artifact_type is not None and row[0] != artifact_type)
            or (suite_id is not None and row[1] != suite_id)
        ):
            raise ArtifactVersionNotFoundError(version_id)
        return row[1]

    def _select_version(
        self,
        connection: sqlite3.Connection,
        session_id: str,
        version_id: str,
    ) -> tuple | None:
        return connection.execute(
            f"""
            SELECT {_VERSION_DETAIL_COLUMNS} FROM artifact_versions
            WHERE version_id = ? AND session_id = ?
            """,
            (version_id, session_id),
        ).fetchone()

    def create_artifact_version(
        self,
        session_id: str,
        *,
        artifact_type: ArtifactType,
        inspection_id: str,
        source_action: SourceAction,
        content: dict[str, object],
        canonical_text: str,
        snapshot_id: str | None = None,
        validation: ValidationReport | None = None,
        approval_status: ApprovalStatus = "pending_review",
        parent_version_id: str | None = None,
        restored_from_version_id: str | None = None,
        suite_id: str | None = None,
    ) -> ArtifactVersionDetail:
        """Append a new immutable head version with the next number in its suite.

        The suite is the explicit `suite_id`, else the suite of the parent or
        restored version, else the session's default suite. Parent and restore
        links must stay inside that suite.
        """
        if approval_status == "rejected":
            raise ApprovalGateError("A version cannot be created already rejected.")
        if artifact_type == "playwright_code" and approval_status != "pending_review":
            raise ApprovalGateError("Code versions are always created pending review.")

        content_json = _canonical_json(content)
        approved_at = _now() if approval_status == "approved" else None

        with self._transaction() as connection:
            self._require_session(connection, session_id)

            if suite_id is not None:
                self._resolve_suite_id(connection, session_id, suite_id)

            if snapshot_id is not None:
                snapshot_row = connection.execute(
                    "SELECT 1 FROM inspection_snapshots WHERE snapshot_id = ? AND session_id = ?",
                    (snapshot_id, session_id),
                ).fetchone()
                if snapshot_row is None:
                    raise SnapshotNotFoundError(snapshot_id)

            for linked_id in (parent_version_id, restored_from_version_id):
                if linked_id is not None:
                    linked_suite = self._require_version_link(
                        connection, session_id, linked_id, artifact_type, suite_id,
                    )
                    suite_id = suite_id or linked_suite

            if suite_id is None:
                suite_id = self._default_suite_id(connection, session_id)

            # Safe without a race: the repository lock serialises all writers.
            next_number = connection.execute(
                """
                SELECT COALESCE(MAX(version_number), 0) + 1 FROM artifact_versions
                WHERE session_id = ? AND artifact_type = ? AND suite_id = ?
                """,
                (session_id, artifact_type, suite_id),
            ).fetchone()[0]

            version_id = uuid4().hex
            connection.execute(
                """
                INSERT INTO artifact_versions (
                    version_id, session_id, suite_id, inspection_id, snapshot_id, artifact_type,
                    version_number, parent_version_id, restored_from_version_id,
                    source_action, approval_status, approved_at, created_at,
                    content, canonical_text, content_sha256, validation
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    version_id,
                    session_id,
                    suite_id,
                    inspection_id,
                    snapshot_id,
                    artifact_type,
                    next_number,
                    parent_version_id,
                    restored_from_version_id,
                    source_action,
                    approval_status,
                    approved_at,
                    _now(),
                    content_json,
                    canonical_text,
                    _sha256(content_json),
                    validation.model_dump_json() if validation else None,
                ),
            )
            row = self._select_version(connection, session_id, version_id)

        return _version_detail_from_row(row)

    def list_artifact_versions(
        self,
        session_id: str,
        artifact_type: ArtifactType,
        suite_id: str | None = None,
    ) -> list[ArtifactVersionSummary]:
        """All versions of one artifact type in one suite, newest first."""
        with self._transaction() as connection:
            self._require_session(connection, session_id)
            suite_id = self._resolve_suite_id(connection, session_id, suite_id)
            rows = connection.execute(
                f"""
                SELECT {_VERSION_SUMMARY_COLUMNS} FROM artifact_versions
                WHERE session_id = ? AND artifact_type = ? AND suite_id = ?
                ORDER BY version_number DESC
                """,
                (session_id, artifact_type, suite_id),
            ).fetchall()

        return [_version_summary_from_row(row) for row in rows]

    def get_artifact_version(
        self,
        session_id: str,
        artifact_type: ArtifactType,
        version_number: int,
        suite_id: str | None = None,
    ) -> ArtifactVersionDetail | None:
        with self._transaction() as connection:
            suite_id = self._resolve_suite_id(connection, session_id, suite_id)
            row = connection.execute(
                f"""
                SELECT {_VERSION_DETAIL_COLUMNS} FROM artifact_versions
                WHERE session_id = ? AND artifact_type = ? AND suite_id = ?
                  AND version_number = ?
                """,
                (session_id, artifact_type, suite_id, version_number),
            ).fetchone()

        return _version_detail_from_row(row) if row else None

    def get_artifact_version_by_id(
        self,
        session_id: str,
        version_id: str,
    ) -> ArtifactVersionDetail | None:
        with self._transaction() as connection:
            row = self._select_version(connection, session_id, version_id)

        return _version_detail_from_row(row) if row else None

    def get_head_artifact_version(
        self,
        session_id: str,
        artifact_type: ArtifactType,
        suite_id: str | None = None,
    ) -> ArtifactVersionDetail | None:
        with self._transaction() as connection:
            suite_id = self._resolve_suite_id(connection, session_id, suite_id)
            row = connection.execute(
                f"""
                SELECT {_VERSION_DETAIL_COLUMNS} FROM artifact_versions
                WHERE session_id = ? AND artifact_type = ? AND suite_id = ?
                ORDER BY version_number DESC LIMIT 1
                """,
                (session_id, artifact_type, suite_id),
            ).fetchone()

        return _version_detail_from_row(row) if row else None

    def decide_artifact_version(
        self,
        session_id: str,
        version_id: str,
        decision: Literal["approve", "reject"],
        note: str | None = None,
    ) -> ArtifactVersionDetail:
        """Record the single human approval decision bound to this exact version."""
        with self._transaction() as connection:
            row = self._select_version(connection, session_id, version_id)

            if row is None:
                raise ArtifactVersionNotFoundError(version_id)

            current = _version_detail_from_row(row)

            if current.approval_status != "pending_review":
                raise ApprovalGateError(
                    f"Version {current.version_number} is already {current.approval_status}."
                )

            if (
                decision == "approve"
                and current.artifact_type == "playwright_code"
                and (current.validation is None or not current.validation.passed)
            ):
                raise ApprovalGateError(
                    "Code that failed pre-execution validation cannot be approved."
                )

            approved = decision == "approve"
            connection.execute(
                """
                UPDATE artifact_versions
                SET approval_status = ?, approved_at = ?, approval_note = ?
                WHERE version_id = ? AND approval_status = 'pending_review'
                """,
                (
                    "approved" if approved else "rejected",
                    _now() if approved else None,
                    note,
                    version_id,
                ),
            )
            row = self._select_version(connection, session_id, version_id)

        return _version_detail_from_row(row)

    
    # Phase 2: execution runs (browser time only)

    def save_execution_run(self, session_id: str, run: ExecutionRunDetail) -> ExecutionRunDetail:
        """Persist a finished run. Refuses runs of code that is not approved."""
        if run.session_id != session_id:
            raise ValueError("Execution run belongs to a different session.")

        with self._transaction() as connection:
            self._require_session(connection, session_id)
            version_row = connection.execute(
                """
                SELECT approval_status FROM artifact_versions
                WHERE version_id = ? AND session_id = ? AND artifact_type = 'playwright_code'
                """,
                (run.code_version_id, session_id),
            ).fetchone()

            if version_row is None:
                raise ArtifactVersionNotFoundError(run.code_version_id)
            if version_row[0] != "approved":
                raise ApprovalGateError("Only approved code versions can have execution runs.")

            connection.execute(
                f"""
                INSERT INTO execution_runs ({_RUN_DETAIL_COLUMNS})
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.run_id,
                    session_id,
                    run.code_version_id,
                    run.target_url,
                    run.status,
                    run.started_at.isoformat(),
                    run.finished_at.isoformat() if run.finished_at else None,
                    run.execution_duration_ms,
                    run.passed_count,
                    run.failed_count,
                    run.total_count,
                    run.stdout,
                    run.stderr,
                    json.dumps(run.blocked_origins),
                ),
            )
            connection.executemany(
                """
                INSERT INTO execution_case_results (
                    run_id, position, test_id, title, status, duration_ms,
                    error_message, traceback, screenshot_base64
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        run.run_id,
                        position,
                        case.test_id,
                        case.title,
                        case.status,
                        case.duration_ms,
                        case.error_message,
                        case.traceback,
                        case.screenshot_base64,
                    )
                    for position, case in enumerate(run.cases)
                ],
            )

        return run

    def list_execution_runs(self, session_id: str) -> list[ExecutionRunSummary]:
        """Run summaries for a session, newest first."""
        with self._transaction() as connection:
            self._require_session(connection, session_id)
            rows = connection.execute(
                f"""
                SELECT {_RUN_SUMMARY_COLUMNS} FROM execution_runs
                WHERE session_id = ?
                ORDER BY started_at DESC, rowid DESC
                """,
                (session_id,),
            ).fetchall()

        return [ExecutionRunSummary(**_run_summary_fields(row)) for row in rows]

    def get_execution_run(self, session_id: str, run_id: str) -> ExecutionRunDetail | None:
        with self._transaction() as connection:
            row = connection.execute(
                f"""
                SELECT {_RUN_DETAIL_COLUMNS} FROM execution_runs
                WHERE run_id = ? AND session_id = ?
                """,
                (run_id, session_id),
            ).fetchone()

            if row is None:
                return None

            case_rows = connection.execute(
                """
                SELECT test_id, title, status, duration_ms, error_message,
                       traceback, screenshot_base64
                FROM execution_case_results WHERE run_id = ? ORDER BY position
                """,
                (run_id,),
            ).fetchall()

        return ExecutionRunDetail(
            **_run_summary_fields(row),
            stdout=row[11],
            stderr=row[12],
            blocked_origins=json.loads(row[13]),
            cases=[
                ExecutionCaseResult(
                    test_id=case[0],
                    title=case[1],
                    status=case[2],
                    duration_ms=case[3],
                    error_message=case[4],
                    traceback=case[5],
                    screenshot_base64=case[6],
                )
                for case in case_rows
            ],
        )

    # Phase 2: maintenance reports
    def save_maintenance_report(
        self,
        session_id: str,
        report: MaintenanceReportResponse,
    ) -> MaintenanceReportResponse:
        if report.session_id != session_id:
            raise ValueError("Maintenance report belongs to a different session.")

        with self._transaction() as connection:
            self._require_session(connection, session_id)

            snapshot_row = connection.execute(
                "SELECT 1 FROM inspection_snapshots WHERE snapshot_id = ? AND session_id = ?",
                (report.baseline_snapshot_id, session_id),
            ).fetchone()
            if snapshot_row is None:
                raise SnapshotNotFoundError(report.baseline_snapshot_id)

            self._require_version_link(
                connection, session_id, report.code_version_id, "playwright_code",
            )
            if report.applied_code_version_id is not None:
                self._require_version_link(
                    connection, session_id, report.applied_code_version_id, "playwright_code",
                )

            connection.execute(
                """
                INSERT INTO maintenance_reports (
                    report_id, session_id, baseline_snapshot_id, rescan_inspection_id,
                    code_version_id, status, created_at, updated_at, data,
                    applied_code_version_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report.report_id,
                    session_id,
                    report.baseline_snapshot_id,
                    report.rescan_inspection_id,
                    report.code_version_id,
                    report.status,
                    report.created_at.isoformat(),
                    _now(),
                    report.model_dump_json(),
                    report.applied_code_version_id,
                ),
            )

        return report

    def get_maintenance_report(
        self,
        session_id: str,
        report_id: str,
    ) -> MaintenanceReportResponse | None:
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT data FROM maintenance_reports WHERE report_id = ? AND session_id = ?",
                (report_id, session_id),
            ).fetchone()

        return MaintenanceReportResponse.model_validate_json(row[0]) if row else None

    def update_maintenance_report(
        self,
        session_id: str,
        report: MaintenanceReportResponse,
        *,
        expected_status: str,
        decision_note: str | None = None,
    ) -> MaintenanceReportResponse:
        """Compare-and-set update: applies only if the stored status is still `expected_status`."""
        if report.session_id != session_id:
            raise ValueError("Maintenance report belongs to a different session.")

        is_final = report.status in ("applied", "rejected")

        try:
            with self._transaction() as connection:
                row = connection.execute(
                    """
                    SELECT status, data FROM maintenance_reports
                    WHERE report_id = ? AND session_id = ?
                    """,
                    (report.report_id, session_id),
                ).fetchone()

                if row is None:
                    raise MaintenanceReportNotFoundError(report.report_id)

                current_status, data = row
                if current_status != expected_status:
                    raise ApprovalGateError(
                        f"Maintenance report is {current_status}, not {expected_status}."
                    )

                stored = MaintenanceReportResponse.model_validate_json(data)
                for field in _REPORT_IDENTITY_FIELDS:
                    if getattr(stored, field) != getattr(report, field):
                        raise ValueError(f"Maintenance report field {field!r} cannot change.")

                if report.applied_code_version_id is not None:
                    self._require_version_link(
                        connection, session_id, report.applied_code_version_id, "playwright_code",
                    )

                connection.execute(
                    """
                    UPDATE maintenance_reports
                    SET status = ?, data = ?, updated_at = ?, applied_code_version_id = ?,
                        decided_at = ?, decision_note = ?
                    WHERE report_id = ? AND session_id = ?
                    """,
                    (
                        report.status,
                        report.model_dump_json(),
                        _now(),
                        report.applied_code_version_id,
                        _now() if is_final else None,
                        decision_note,
                        report.report_id,
                        session_id,
                    ),
                )
        except sqlite3.IntegrityError as error:
            # Raised by trg_maintenance_reports_final for already-final reports.
            raise ApprovalGateError("Maintenance report has already been decided.") from error

        return report
