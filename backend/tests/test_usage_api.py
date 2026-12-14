"""HTTP tests for /usage: per-role model telemetry, strictly separate execution telemetry."""

import unittest
from datetime import datetime, timedelta, timezone

from backend.app.routes.usage import router as usage_router
from backend.app.schemas.execution import ExecutionCaseResult, ExecutionRunDetail
from backend.app.schemas.model_usage import ModelUsage
from backend.app.versioning import render_canonical_text
from backend.tests.phase2_fixtures import CODE, Phase2Env, make_inspection, validation


START = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)


def usage(tokens, ms, reused=False):
    return ModelUsage(model="qwen", total_tokens=tokens, response_time_ms=ms, reused=reused)


class UsageApiTests(unittest.TestCase):
    def setUp(self):
        self.env = Phase2Env(usage_router)
        self.env.seed_session("s1")
        self.env.seed_session("s2")
        self.repo = self.env.repo
        self.client = self.env.client
        self.code = self.env.approve("s1", self.env.save_version())
        self.run_count = 0

    def tearDown(self):
        self.env.close()

    def get(self, session_id="s1", **params):
        response = self.client.get(f"/sessions/{session_id}/usage", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def save_run(self, status, duration_ms, version=None, cases=2):
        self.run_count += 1
        version = version or self.code
        self.repo.save_execution_run("s1", ExecutionRunDetail(
            run_id=f"r{self.run_count}",
            session_id="s1",
            code_version_id=version.version_id,
            target_url="http://127.0.0.1:8000/v1",
            status=status,
            started_at=START + timedelta(minutes=self.run_count),
            execution_duration_ms=duration_ms,
            passed_count=cases if status == "passed" else 0,
            failed_count=0 if status == "passed" else cases,
            total_count=cases,
            cases=[
                ExecutionCaseResult(test_id=f"TC-{i:03d}", title="t", status="passed", duration_ms=1)
                for i in range(cases)
            ],
        ))

    def seed_model_calls(self):
        inspection = self.env.inspections["s1"]
        self.repo.add_model_call("s1", usage(100, 1000), inspection, ["E1"], "test_cases")  # Phase 1 style
        self.repo.add_model_call("s1", usage(300, 3000), inspection, agent_role="planner")
        self.repo.add_model_call("s1", usage(500, 4000), inspection, agent_role="coder",
                                 artifact_version_id=self.code.version_id)
        self.repo.add_model_call("s1", usage(700, 6000), inspection, agent_role="coder")
        self.repo.add_model_call("s1", usage(9999, 1, reused=True), inspection, agent_role="coder")

    # -- model telemetry ----------------------------------------------------

    def test_empty_session_has_empty_but_well_formed_telemetry(self):
        body = self.get()
        self.assertEqual(body["summary"]["call_count"], 0)
        self.assertIsNone(body["summary"]["average_total_tokens"])
        self.assertEqual(body["summary_by_agent_role"], {})
        self.assertEqual(body["calls"], [])
        self.assertEqual(body["execution"]["run_count"], 0)
        self.assertEqual(body["execution"]["total_execution_duration_ms"], 0)
        self.assertIsNone(body["execution"]["average_execution_duration_ms"])

    def test_summary_is_split_by_agent_role_with_the_same_rules(self):
        self.seed_model_calls()
        body = self.get()

        overall = body["summary"]
        self.assertEqual(overall["call_count"], 5)
        self.assertEqual(overall["reused_call_count"], 1)
        self.assertEqual(overall["total_tokens"], 1600)
        self.assertEqual(overall["average_response_time_ms"], 3500)
        self.assertEqual(overall["average_total_tokens"], 400)

        roles = body["summary_by_agent_role"]
        self.assertEqual(sorted(roles), ["coder", "planner", "unassigned"])
        self.assertEqual(roles["coder"]["call_count"], 3)
        self.assertEqual(roles["coder"]["fresh_call_count"], 2)
        self.assertEqual(roles["coder"]["total_tokens"], 1200)
        self.assertEqual(roles["coder"]["average_response_time_ms"], 5000)
        self.assertEqual(roles["coder"]["average_total_tokens"], 600)
        self.assertEqual(roles["planner"]["average_response_time_ms"], 3000)
        self.assertEqual(roles["unassigned"]["total_tokens"], 100)

        # Role groups always add up to the overall summary.
        self.assertEqual(sum(r["call_count"] for r in roles.values()), overall["call_count"])
        self.assertEqual(sum(r["total_tokens"] for r in roles.values()), overall["total_tokens"])

    def test_calls_expose_role_and_produced_version(self):
        self.seed_model_calls()
        calls = self.get()["calls"]
        self.assertIsNone(calls[0]["agent_role"])
        self.assertEqual(calls[2]["agent_role"], "coder")
        self.assertEqual(calls[2]["artifact_version_id"], self.code.version_id)

    # -- execution telemetry ------------------------------------------------

    def test_execution_counts_every_outcome_and_times_runs(self):
        self.save_run("passed", 2000, cases=3)
        self.save_run("failed", 3000)
        self.save_run("error", 1000)
        self.save_run("timeout", 9000)

        execution = self.get()["execution"]
        self.assertEqual(execution["run_count"], 4)
        self.assertEqual(
            [execution[f"{k}_run_count"] for k in ("passed", "failed", "error", "timeout")],
            [1, 1, 1, 1],
        )
        self.assertEqual(execution["total_case_count"], 9)
        self.assertEqual(execution["total_execution_duration_ms"], 15000)
        self.assertEqual(execution["average_execution_duration_ms"], 3750)
        self.assertEqual(execution["max_execution_duration_ms"], 9000)

    def test_model_and_execution_timing_are_never_blended(self):
        self.seed_model_calls()
        before = self.get()

        self.save_run("timeout", 90000)
        after = self.get()

        self.assertEqual(after["summary"], before["summary"], "A browser run must not move model stats.")
        self.assertEqual(after["summary_by_agent_role"], before["summary_by_agent_role"])
        self.assertEqual(after["execution"]["average_execution_duration_ms"], 90000)

        self.repo.add_model_call("s1", usage(10, 50), agent_role="coder")
        latest = self.get()
        self.assertEqual(latest["execution"], after["execution"], "A model call must not move execution stats.")

    def test_inspection_filter_applies_to_model_and_execution(self):
        self.repo.add_inspection("s1", make_inspection("i-v2", url="http://127.0.0.1:8000/v2"))
        snapshot = self.repo.freeze_snapshot("s1", "i-v2")
        repaired = self.repo.create_artifact_version(
            "s1",
            artifact_type="playwright_code",
            inspection_id="i-v2",
            snapshot_id=snapshot.snapshot_id,
            source_action="maintenance_repair",
            content=CODE,
            canonical_text=render_canonical_text("playwright_code", CODE),
            validation=validation(),
        )
        repaired = self.env.approve("s1", repaired)

        self.save_run("passed", 1000)
        self.save_run("failed", 4000, version=repaired)
        self.repo.add_model_call("s1", usage(100, 100), "i-v2", agent_role="coder")

        scoped = self.get(inspection_id="i-v2")
        self.assertEqual(scoped["execution"]["run_count"], 1)
        self.assertEqual(scoped["execution"]["max_execution_duration_ms"], 4000)
        self.assertEqual(scoped["summary"]["call_count"], 1)
        self.assertEqual(list(scoped["summary_by_agent_role"]), ["coder"])

        self.assertEqual(self.get()["execution"]["run_count"], 2)

    def test_telemetry_is_scoped_to_the_session(self):
        self.seed_model_calls()
        self.save_run("passed", 1000)
        other = self.get("s2")
        self.assertEqual(other["summary"]["call_count"], 0)
        self.assertEqual(other["execution"]["run_count"], 0)
        self.assertEqual(self.client.get("/sessions/nope/usage").status_code, 404)


if __name__ == "__main__":
    unittest.main()
