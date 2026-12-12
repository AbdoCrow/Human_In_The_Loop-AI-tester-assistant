import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from backend.app.schemas.inspection import InspectionResponse
from backend.app.schemas.sessions import Session
from backend.app.schemas.model_usage import ModelCallRecord, ModelUsage, ModelUsageSummary


SCHEMA = """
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

-- TODO(Member 3): Add Phase 2 SQLite tables below:
-- 1. `inspection_snapshots` (frozen immutable evidence copies for plans, code, and maintenance baselines)
-- 2. `artifact_versions` (immutable version history for `test_plan` and `playwright_code` with approval_status)
-- 3. `execution_runs` and `execution_case_results` (separate browser execution duration, status, tracebacks, screenshots)
-- 4. `maintenance_reports` (rescan comparison evidence, ambiguity clarifications, proposed repairs)
-- Also run a safe startup migration via `PRAGMA table_info(model_calls)` to add `agent_role TEXT`
-- and `artifact_version_id TEXT` without breaking existing SQLite files.
"""


class SessionNotFoundError(LookupError):
    pass


class InspectionNotFoundError(LookupError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

def _usage_filter(session_id: str, inspection_id: str | None) -> tuple[str, list[str]]:
    condition = "session_id = ?"
    params = [session_id]

    if inspection_id is not None:
        condition += " AND inspection_id = ?"
        params.append(inspection_id)

    return condition, params

class SessionRepository:
    """Saves and loads sessions, inspections, tester scope and messages in SQLite."""

    def __init__(self, database_path: Path):
        database_path = Path(database_path)
        database_path.parent.mkdir(parents=True, exist_ok=True)

        # FastAPI may call us from different threads, so one shared connection
        # is protected with a lock instead of being tied to its creating thread.
        self._lock = threading.Lock()
        self._connection = sqlite3.connect(database_path, check_same_thread=False)
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.executescript(SCHEMA)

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
    ) -> int:
        with self._transaction() as connection:
            self._require_session(connection, session_id)
            cursor = connection.execute(
                """
                INSERT INTO model_calls (
                    session_id, inspection_id, element_ids, purpose, created_at,
                    model, provider, setup, prompt_tokens, completion_tokens,
                    total_tokens, tokens_estimated, response_time_ms, reused
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                       response_time_ms, reused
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
            )
            for row in rows
        ]

    def get_usage_summary(
        self,
        session_id: str,
        inspection_id: str | None = None,
    ) -> ModelUsageSummary:
        condition, params = _usage_filter(session_id, inspection_id)

        with self._transaction() as connection:
            row = connection.execute(
                f"""
                SELECT COUNT(*),
                       COALESCE(SUM(reused), 0),
                       SUM(CASE WHEN reused = 0 THEN total_tokens END),
                       COALESCE(MAX(CASE WHEN reused = 0 THEN tokens_estimated END), 0),
                       AVG(CASE WHEN reused = 0 THEN response_time_ms END)
                FROM model_calls WHERE {condition}
                """,
                params,
            ).fetchone()

        call_count, reused_count, total_tokens, estimated, average_time = row

        return ModelUsageSummary(
            call_count=call_count,
            fresh_call_count=call_count - reused_count,
            reused_call_count=reused_count,
            total_tokens=total_tokens,
            tokens_estimated=bool(estimated),
            average_response_time_ms=average_time,
        )
