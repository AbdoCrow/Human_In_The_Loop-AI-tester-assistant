"""Phase 2 repository: execution runs, maintenance reports, model call attribution."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.app.persistence import (
    ApprovalGateError,
    ArtifactVersionNotFoundError,
    MaintenanceReportNotFoundError,
    SessionRepository,
)
from backend.app.schemas.artifacts import ValidationReport
from backend.app.schemas.execution import ExecutionCaseResult, ExecutionRunDetail
from backend.app.schemas.inspection import InspectionResponse
from backend.app.schemas.maintenance import LocatorDiffItem, MaintenanceReportResponse
from backend.app.schemas.model_usage import ModelUsage


NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)

CODE = {
    "page_object_filename": "login_page.py",
    "page_object_code": "class LoginPage: ...\n",
    "test_spec_filename": "test_login.py",
    "test_spec_code": "def test_login(page): ...\n",
    "element_bindings": {"login_button": "E1"},
}


def make_inspection(inspection_id: str) -> InspectionResponse:
    return InspectionResponse(
        inspection_id=inspection_id,
        url="https://example.com",
        inspected_at=NOW,
        elements=[{
            "element_id": "E1",
            "label": "button Login",
            "role": "button",
            "locator": "get_by_role('button', name='Login')",
            "match_count": 1,
        }],
        preview={
            "image_base64": "abc", "viewport_width": 10, "viewport_height": 10,
            "scroll_x": 0, "scroll_y": 0, "page_width": 10, "page_height": 10,
        },
    )


def passed_report() -> ValidationReport:
    return ValidationReport(
        passed=True, syntax_ok=True, security_ok=True,
        pom_structure_ok=True, locators_verified=True,
    )


class RunsAndReportsTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.repo = SessionRepository(Path(self.folder.name) / "test.db")
        self.versions = {}
        self.snapshots = {}
        for session_id, inspection_id in (("s1", "i1"), ("s2", "i2")):
            self.repo.create_session(session_id)
            self.repo.add_inspection(session_id, make_inspection(inspection_id))
            self.snapshots[session_id] = self.repo.freeze_snapshot(session_id, inspection_id)
            self.versions[session_id] = self.new_version(session_id, approve=True)

    def tearDown(self):
        self.repo.close()
        self.folder.cleanup()

    def new_version(self, session_id="s1", approve=False):
        version = self.repo.create_artifact_version(
            session_id,
            artifact_type="playwright_code",
            inspection_id="i1" if session_id == "s1" else "i2",
            snapshot_id=self.snapshots[session_id].snapshot_id,
            source_action="ai_generated",
            content=CODE,
            canonical_text="code",
            validation=passed_report(),
        )
        if approve:
            version = self.repo.decide_artifact_version(session_id, version.version_id, "approve")
        return version

    def make_run(self, run_id="r1", session_id="s1", version_id=None, started_at=NOW):
        return ExecutionRunDetail(
            run_id=run_id,
            session_id=session_id,
            code_version_id=version_id or self.versions[session_id].version_id,
            target_url="http://127.0.0.1:8000/v1",
            status="failed",
            started_at=started_at,
            finished_at=started_at + timedelta(seconds=2),
            execution_duration_ms=2000,
            passed_count=1,
            failed_count=1,
            total_count=2,
            stdout="2 tests",
            blocked_origins=["https://tracker.example"],
            cases=[
                ExecutionCaseResult(test_id="TC1", title="login ok", status="passed", duration_ms=800),
                ExecutionCaseResult(
                    test_id="TC2", title="bad password", status="failed", duration_ms=1200,
                    error_message="AssertionError", traceback="Traceback ...",
                    screenshot_base64="iVBOR",
                ),
            ],
        )

    def make_report(self, report_id="m1", status="proposal_ready"):
        return MaintenanceReportResponse(
            report_id=report_id,
            session_id="s1",
            baseline_snapshot_id=self.snapshots["s1"].snapshot_id,
            rescan_inspection_id="i1",
            code_version_id=self.versions["s1"].version_id,
            status=status,
            created_at=NOW,
            diff_items=[
                LocatorDiffItem(
                    baseline_element_id="E1",
                    pom_property_name="login_button",
                    old_label="button Login",
                    old_locator="page.get_by_role('button', name='Login')",
                    status="locator_changed_clear",
                )
            ],
        )

    # -- execution runs -----------------------------------------------------

    def test_run_round_trips_with_ordered_cases(self):
        self.repo.save_execution_run("s1", self.make_run())
        run = self.repo.get_execution_run("s1", "r1")

        self.assertEqual(run.execution_duration_ms, 2000)
        self.assertEqual(run.blocked_origins, ["https://tracker.example"])
        self.assertEqual([c.test_id for c in run.cases], ["TC1", "TC2"])
        self.assertEqual(run.cases[1].screenshot_base64, "iVBOR")

    def test_runs_are_listed_newest_first(self):
        self.repo.save_execution_run("s1", self.make_run("old", started_at=NOW))
        self.repo.save_execution_run("s1", self.make_run("new", started_at=NOW + timedelta(minutes=5)))
        self.assertEqual([r.run_id for r in self.repo.list_execution_runs("s1")], ["new", "old"])

    def test_run_of_unapproved_code_is_refused(self):
        pending = self.new_version("s1", approve=False)
        with self.assertRaises(ApprovalGateError):
            self.repo.save_execution_run("s1", self.make_run(version_id=pending.version_id))
        self.assertEqual(self.repo.list_execution_runs("s1"), [])

    def test_run_of_another_sessions_code_is_refused(self):
        with self.assertRaises(ArtifactVersionNotFoundError):
            self.repo.save_execution_run(
                "s1", self.make_run(version_id=self.versions["s2"].version_id),
            )
        with self.assertRaises(ValueError):
            self.repo.save_execution_run("s1", self.make_run(session_id="s2"))

    def test_runs_are_not_visible_across_sessions(self):
        self.repo.save_execution_run("s1", self.make_run())
        self.assertIsNone(self.repo.get_execution_run("s2", "r1"))

    # -- maintenance reports ------------------------------------------------

    def test_report_round_trips(self):
        self.repo.save_maintenance_report("s1", self.make_report())
        stored = self.repo.get_maintenance_report("s1", "m1")
        self.assertEqual(stored.status, "proposal_ready")
        self.assertEqual(stored.diff_items[0].pom_property_name, "login_button")
        self.assertIsNone(self.repo.get_maintenance_report("s2", "m1"))

    def test_report_can_be_decided_only_once(self):
        self.repo.save_maintenance_report("s1", self.make_report())
        repaired = self.new_version("s1")

        applied = self.make_report(status="applied")
        applied.applied_code_version_id = repaired.version_id
        self.repo.update_maintenance_report(
            "s1", applied, expected_status="proposal_ready", decision_note="looks right",
        )
        self.assertEqual(self.repo.get_maintenance_report("s1", "m1").status, "applied")

        # Second decision, whether by stale status or by forcing the right one.
        with self.assertRaises(ApprovalGateError):
            self.repo.update_maintenance_report(
                "s1", self.make_report(status="rejected"), expected_status="proposal_ready",
            )
        with self.assertRaises(ApprovalGateError):
            self.repo.update_maintenance_report(
                "s1", self.make_report(status="rejected"), expected_status="applied",
            )

    def test_report_identity_cannot_change(self):
        self.repo.save_maintenance_report("s1", self.make_report(status="clarification_required"))
        moved = self.make_report(status="proposal_ready")
        moved.rescan_inspection_id = "i-other"
        with self.assertRaises(ValueError):
            self.repo.update_maintenance_report(
                "s1", moved, expected_status="clarification_required",
            )

    def test_updating_unknown_report_is_reported(self):
        with self.assertRaises(MaintenanceReportNotFoundError):
            self.repo.update_maintenance_report(
                "s1", self.make_report(), expected_status="proposal_ready",
            )

    # -- model call attribution ---------------------------------------------

    def test_model_calls_carry_role_and_version(self):
        usage = ModelUsage(model="qwen2.5-coder", response_time_ms=900)
        version_id = self.versions["s1"].version_id

        tagged = self.repo.add_model_call(
            "s1", usage, "i1", agent_role="coder", artifact_version_id=version_id,
        )
        legacy = self.repo.add_model_call("s1", usage, "i1", ["E1"], "test_cases")

        calls = {c.call_id: c for c in self.repo.list_model_calls("s1")}
        self.assertEqual(calls[tagged].agent_role, "coder")
        self.assertEqual(calls[tagged].artifact_version_id, version_id)
        self.assertIsNone(calls[legacy].agent_role)

    def test_unknown_role_and_foreign_version_are_rejected(self):
        usage = ModelUsage(model="m", response_time_ms=1)
        with self.assertRaises(ValueError):
            self.repo.add_model_call("s1", usage, agent_role="executor")
        with self.assertRaises(ArtifactVersionNotFoundError):
            self.repo.add_model_call(
                "s1", usage, artifact_version_id=self.versions["s2"].version_id,
            )

    def test_calls_are_linked_to_a_version_once(self):
        usage = ModelUsage(model="m", response_time_ms=1)
        first = self.repo.add_model_call("s1", usage, agent_role="coder")
        second = self.repo.add_model_call("s1", usage, agent_role="coder")
        v1 = self.versions["s1"].version_id
        v2 = self.new_version("s1").version_id

        self.assertEqual(self.repo.link_model_calls_to_version("s1", [first, second], v1), 2)
        # Already-attributed calls are never re-pointed.
        self.assertEqual(self.repo.link_model_calls_to_version("s1", [first], v2), 0)
        with self.assertRaises(ArtifactVersionNotFoundError):
            self.repo.link_model_calls_to_version("s1", [first], self.versions["s2"].version_id)


if __name__ == "__main__":
    unittest.main()