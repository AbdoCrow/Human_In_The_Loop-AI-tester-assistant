"""Phase 2 storage schema: migration safety and database-level immutability."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend.app.persistence import SCHEMA_VERSION, SessionRepository


NOW = "2026-12-13T00:00:00+00:00"

# Exact Phase 1 shape of the tables a migrated file already has.
PHASE1_DDL = """
CREATE TABLE sessions (
    session_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    active_inspection_id TEXT,
    testing_goal TEXT,
    selected_element_ids TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE model_calls (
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
"""

PHASE2_TABLES = {
    "inspection_snapshots",
    "test_suites",
    "artifact_versions",
    "execution_runs",
    "execution_case_results",
    "maintenance_reports",
}


class Phase2StorageSchemaTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "phase2.db"
        self.repo: SessionRepository | None = None

    def tearDown(self):
        if self.repo is not None:
            self.repo.close()
        self._tmp.cleanup()

    # -- helpers ------------------------------------------------------------

    def open_repo(self) -> SessionRepository:
        if self.repo is not None:
            self.repo.close()
        self.repo = SessionRepository(self.db_path)
        return self.repo

    def sql(self, statement: str, params: tuple = ()) -> sqlite3.Cursor:
        with self.repo._transaction() as connection:
            return connection.execute(statement, params)

    def columns(self, table: str) -> set[str]:
        return {row[1] for row in self.sql(f"PRAGMA table_info({table})").fetchall()}

    def user_version(self) -> int:
        return self.sql("PRAGMA user_version").fetchone()[0]

    def seed(self, session_id: str = "s1") -> None:
        self.repo.create_session(session_id)
        self.sql(
            """
            INSERT INTO inspection_snapshots
                (snapshot_id, session_id, source_inspection_id, url,
                 created_at, content_sha256, data)
            VALUES (?, ?, 'i1', 'https://example.com', ?, 'abc', '{}')
            """,
            (f"snap-{session_id}", session_id, NOW),
        )
        self.add_suite(f"suite-{session_id}", session_id)

    def add_suite(self, suite_id: str, session_id: str = "s1") -> None:
        self.sql(
            """
            INSERT INTO test_suites (suite_id, session_id, suite_key, name, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (suite_id, session_id, suite_id, suite_id, NOW),
        )

    def insert_version(
        self,
        version_id: str = "v1",
        version_number: int = 1,
        status: str = "pending_review",
        session_id: str = "s1",
        suite_id: str | None = None,
    ) -> None:
        self.sql(
            """
            INSERT INTO artifact_versions
                (version_id, session_id, suite_id, inspection_id, snapshot_id, artifact_type,
                 version_number, source_action, approval_status, created_at,
                 content, canonical_text, content_sha256)
            VALUES (?, ?, ?, 'i1', ?, 'playwright_code', ?, 'ai_generated', ?, ?,
                    '{}', '', 'abc')
            """,
            (version_id, session_id, suite_id or f"suite-{session_id}",
             f"snap-{session_id}", version_number, status, NOW),
        )

    # -- migration ----------------------------------------------------------

    def test_fresh_database_has_phase2_tables_and_columns(self):
        self.open_repo()
        tables = {
            row[0]
            for row in self.sql("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        self.assertTrue(PHASE2_TABLES.issubset(tables))
        self.assertIn("agent_role", self.columns("model_calls"))
        self.assertIn("artifact_version_id", self.columns("model_calls"))
        self.assertEqual(self.user_version(), SCHEMA_VERSION)

    def test_phase1_database_is_migrated_without_losing_rows(self):
        legacy = sqlite3.connect(self.db_path)
        legacy.executescript(PHASE1_DDL)
        legacy.execute("INSERT INTO sessions (session_id, created_at) VALUES ('old', ?)", (NOW,))
        legacy.execute(
            """
            INSERT INTO model_calls (session_id, created_at, model, total_tokens, response_time_ms)
            VALUES ('old', ?, 'llama3', 42, 1234.5)
            """,
            (NOW,),
        )
        legacy.commit()
        legacy.close()

        repo = self.open_repo()

        self.assertIn("agent_role", self.columns("model_calls"))
        self.assertIn("artifact_version_id", self.columns("model_calls"))
        self.assertEqual(self.user_version(), SCHEMA_VERSION)

        calls = repo.list_model_calls("old")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].total_tokens, 42)
        self.assertEqual(calls[0].response_time_ms, 1234.5)
        self.assertIsNone(calls[0].agent_role)
        self.assertIsNone(calls[0].artifact_version_id)

    def test_migration_is_idempotent(self):
        self.open_repo()
        before = self.columns("model_calls")
        self.open_repo()
        self.open_repo()
        self.assertEqual(self.columns("model_calls"), before)
        self.assertEqual(self.user_version(), SCHEMA_VERSION)

    # -- immutability -------------------------------------------------------

    def test_snapshot_cannot_be_updated(self):
        self.open_repo()
        self.seed()
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("UPDATE inspection_snapshots SET data = '{\"x\":1}' WHERE snapshot_id = 'snap-s1'")

    def test_version_number_is_unique_per_session_type_and_suite(self):
        self.open_repo()
        self.seed("s1")
        self.seed("s2")
        self.insert_version("v1", 1, session_id="s1")
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert_version("v1-dup", 1, session_id="s1")
        # Same number in another session, or another suite of the same session, is fine.
        self.insert_version("v1-other", 1, session_id="s2")
        self.add_suite("suite-search", "s1")
        self.insert_version("v1-search", 1, suite_id="suite-search")

    def test_version_suite_cannot_change(self):
        self.open_repo()
        self.seed()
        self.add_suite("suite-search", "s1")
        self.insert_version("v1")
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("UPDATE artifact_versions SET suite_id = 'suite-search' WHERE version_id = 'v1'")
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("UPDATE test_suites SET suite_key = 'other' WHERE suite_id = 'suite-search'")

    def test_pending_version_can_be_approved_exactly_once(self):
        self.open_repo()
        self.seed()
        self.insert_version()

        self.sql(
            "UPDATE artifact_versions SET approval_status = 'approved', approved_at = ? WHERE version_id = 'v1'",
            (NOW,),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("UPDATE artifact_versions SET approval_status = 'rejected' WHERE version_id = 'v1'")

    def test_rejected_version_cannot_be_reapproved(self):
        self.open_repo()
        self.seed()
        self.insert_version(status="rejected")
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("UPDATE artifact_versions SET approval_status = 'approved' WHERE version_id = 'v1'")

    def test_version_content_cannot_change_even_while_pending(self):
        self.open_repo()
        self.seed()
        self.insert_version()
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("UPDATE artifact_versions SET content = '{\"evil\":1}' WHERE version_id = 'v1'")
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("UPDATE artifact_versions SET validation = '{\"passed\":true}' WHERE version_id = 'v1'")

    def test_unknown_approval_status_is_rejected(self):
        self.open_repo()
        self.seed()
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert_version(status="auto_approved")

    def test_execution_runs_are_append_only(self):
        self.open_repo()
        self.seed()
        self.insert_version(status="approved")
        self.sql(
            """
            INSERT INTO execution_runs
                (run_id, session_id, code_version_id, target_url, status,
                 started_at, execution_duration_ms)
            VALUES ('r1', 's1', 'v1', 'https://example.com', 'failed', ?, 900)
            """,
            (NOW,),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("UPDATE execution_runs SET status = 'passed' WHERE run_id = 'r1'")

    def test_finalized_maintenance_report_cannot_change(self):
        self.open_repo()
        self.seed()
        self.insert_version(status="approved")
        self.sql(
            """
            INSERT INTO maintenance_reports
                (report_id, session_id, baseline_snapshot_id, rescan_inspection_id,
                 code_version_id, status, created_at, updated_at, data)
            VALUES ('m1', 's1', 'snap-s1', 'i2', 'v1', 'proposal_ready', ?, ?, '{}')
            """,
            (NOW, NOW),
        )
        # Open report may progress to a final state once...
        self.sql("UPDATE maintenance_reports SET status = 'rejected' WHERE report_id = 'm1'")
        # ...but never be decided again.
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("UPDATE maintenance_reports SET status = 'applied' WHERE report_id = 'm1'")


if __name__ == "__main__":
    unittest.main()