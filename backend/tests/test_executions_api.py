"""HTTP tests for the server-side run gate and execution run persistence.

Member 2's worker is replaced by a fake that records how it was called, so every
refused request can also prove the worker never started.
"""

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from backend.app.routes.executions import router as executions_router
from backend.app.schemas.execution import ExecutionCaseResult, ExecutionRunDetail
from backend.tests.phase2_fixtures import CODE, PLAN, Phase2Env


WORKER = "backend.app.routes.executions.execute_approved_code"


class FakeWorker:
    def __init__(self, *, wrong_version: bool = False):
        self.calls: list[dict] = []
        self.wrong_version = wrong_version

    async def __call__(self, **kwargs) -> ExecutionRunDetail:
        self.calls.append(kwargs)
        started = datetime.now(timezone.utc) + timedelta(seconds=len(self.calls))
        return ExecutionRunDetail(
            run_id=f"run-{len(self.calls)}",
            session_id=kwargs["session_id"],
            code_version_id="someone-else" if self.wrong_version else kwargs["code_version_id"],
            target_url=kwargs["target_url"],
            status="failed",
            started_at=started,
            finished_at=started + timedelta(seconds=3),
            execution_duration_ms=3000,
            passed_count=1,
            failed_count=1,
            total_count=2,
            blocked_origins=["https://ads.example"],
            cases=[
                ExecutionCaseResult(test_id="TC-001", title="login", status="passed", duration_ms=1000),
                ExecutionCaseResult(
                    test_id="TC-002", title="bad pw", status="failed", duration_ms=2000,
                    error_message="AssertionError", traceback="Traceback ...", screenshot_base64="iVBOR",
                ),
            ],
        )


class ExecutionsApiTests(unittest.TestCase):
    def setUp(self):
        self.env = Phase2Env(executions_router)
        self.env.seed_session("s1")
        self.env.seed_session("s2")
        self.client = self.env.client
        self.plan = self.env.save_version(
            artifact_type="test_plan", content=PLAN, approval_status="approved",
        )
        self.linked_code = {**CODE, "plan_version_id": self.plan.version_id}

    def tearDown(self):
        self.env.close()

    def approved_code(self, session_id="s1"):
        content = self.linked_code if session_id == "s1" else CODE
        return self.env.approve(session_id, self.env.save_version(session_id, content=content))

    def execute(self, version_id, worker=None, session_id="s1", **body):
        worker = worker or FakeWorker()
        with patch(WORKER, new=worker):
            response = self.client.post(
                f"/sessions/{session_id}/executions", json={"code_version_id": version_id, **body},
            )
        return response, worker

    def assert_refused(self, response, worker, code):
        self.assertEqual(response.status_code, code, response.text)
        self.assertEqual(worker.calls, [], "The worker must never start when the gate refuses.")
        self.assertEqual(self.env.repo.list_execution_runs("s1"), [])

    # -- the happy path -----------------------------------------------------

    def test_approved_code_runs_against_frozen_url_and_is_persisted(self):
        version = self.approved_code()
        response, worker = self.execute(version.version_id)
        self.assertEqual(response.status_code, 200, response.text)

        call = worker.calls[0]
        snapshot = self.env.repo.get_snapshot("s1", version.snapshot_id)
        self.assertEqual(call["target_url"], snapshot.url)
        self.assertEqual(call["code_payload"].page_object_code, CODE["page_object_code"])
        self.assertIsNone(call["test_ids"])

        run_id = response.json()["run_id"]
        detail = self.client.get(f"/sessions/s1/executions/{run_id}").json()
        self.assertEqual(detail["execution_duration_ms"], 3000)
        self.assertEqual([c["status"] for c in detail["cases"]], ["passed", "failed"])
        self.assertEqual(detail["cases"][1]["screenshot_base64"], "iVBOR")

    def test_client_cannot_redirect_the_target(self):
        version = self.approved_code()
        response, worker = self.execute(version.version_id, target_url="https://evil.example")
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(worker.calls[0]["target_url"], "https://evil.example")

    # -- gate bypass attempts -----------------------------------------------

    def test_pending_code_cannot_run(self):
        pending = self.env.save_version(content=self.linked_code)
        self.assert_refused(*self.execute(pending.version_id), 409)

    def test_rejected_code_cannot_run(self):
        version = self.env.save_version(content=self.linked_code)
        self.env.repo.decide_artifact_version("s1", version.version_id, "reject")
        self.assert_refused(*self.execute(version.version_id), 409)

    def test_edited_copy_of_approved_code_cannot_run_until_approved(self):
        v1 = self.approved_code()
        edited = {**self.linked_code, "test_spec_code": "def test_tc_001(page):\n    assert page\n"}
        v2 = self.env.save_version(content=edited, source_action="human_edit", parent_version_id=v1.version_id)

        self.assert_refused(*self.execute(v2.version_id), 409)
        # The previously approved version keeps its own approval.
        self.assertEqual(self.execute(v1.version_id)[0].status_code, 200)

    def test_approved_row_with_failed_validation_is_still_refused(self):
        # Simulate tampered/legacy data: the trigger allows flipping only the approval stamp.
        version = self.env.save_version(content=self.linked_code, passed=False)
        with self.env.repo._transaction() as connection:
            connection.execute(
                "UPDATE artifact_versions SET approval_status = 'approved' WHERE version_id = ?",
                (version.version_id,),
            )
        self.assert_refused(*self.execute(version.version_id), 409)

    def test_foreign_or_wrong_type_versions_are_not_found(self):
        foreign = self.approved_code("s2")
        self.assert_refused(*self.execute(foreign.version_id), 404)
        self.assert_refused(*self.execute(self.plan.version_id), 404)
        self.assert_refused(*self.execute("missing"), 404)

    def test_test_id_subset_must_come_from_the_approved_plan(self):
        version = self.approved_code()
        self.assert_refused(*self.execute(version.version_id, test_ids=["TC-404"]), 422)
        self.assert_refused(*self.execute(version.version_id, test_ids=[]), 422)

        response, worker = self.execute(version.version_id, test_ids=["TC-001"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(worker.calls[0]["test_ids"], ["TC-001"])

    # -- worker problems ----------------------------------------------------

    def test_missing_execution_engine_returns_503(self):
        version = self.approved_code()
        with patch("backend.app.routes.executions.execute_approved_code", side_effect=NotImplementedError):
            response = self.client.post("/sessions/s1/executions", json={"code_version_id": version.version_id})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.env.repo.list_execution_runs("s1"), [])

    def test_worker_result_for_another_version_is_not_saved(self):
        version = self.approved_code()
        response, _ = self.execute(version.version_id, worker=FakeWorker(wrong_version=True))
        self.assertEqual(response.status_code, 502)
        self.assertEqual(self.env.repo.list_execution_runs("s1"), [])

    # -- reading runs -------------------------------------------------------

    def test_runs_are_listed_newest_first_and_scoped_to_the_session(self):
        version = self.approved_code()
        worker = FakeWorker()
        self.execute(version.version_id, worker=worker)
        self.execute(version.version_id, worker=worker)

        runs = self.client.get("/sessions/s1/executions").json()
        self.assertEqual([r["run_id"] for r in runs], ["run-2", "run-1"])
        self.assertNotIn("cases", runs[0])

        self.assertEqual(self.client.get("/sessions/s2/executions").json(), [])
        self.assertEqual(self.client.get("/sessions/s2/executions/run-1").status_code, 404)
        self.assertEqual(self.client.get("/sessions/nope/executions").status_code, 404)
        self.assertEqual(self.client.get("/sessions/nope/executions/run-1").status_code, 404)


if __name__ == "__main__":
    unittest.main()
