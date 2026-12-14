"""End-to-end Phase 2 integration suite against the real FastAPI app (`backend.app.main`).

Only external boundaries are faked: the LLM call (planner + coder), the Playwright
inspection runner, Member 2's isolated execution worker and Member 2's repair engine.
Persistence, SQLite triggers, LangGraph workflows, the 4-layer validator, the
Assertion Integrity Auditor, versioning and every approval gate run for real.
"""

import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.persistence import SessionRepository
from backend.app.schemas.model_usage import ModelUsage
from backend.app.schemas.workflow import DesignReply
from backend.tests.test_code_api import ELEMENTS, STRONGER_SPEC, VALID
from backend.tests.test_executions_api import FakeWorker
from backend.tests.test_maintenance_api import RESCAN_ELEMENTS, FakeEngine, FakeRunner


V1_URL = "http://127.0.0.1:8000/v1"
V2_URL = "http://127.0.0.1:8000/v2"

PLANNER_REPLY = {
    "status": "ready_for_review",
    "evidence_summary": {
        "observed_facts": ["An Email field and a Sign In button are visible."],
        "confirmed_business_rules": [],
        "explicit_assumptions": ["The Email field starts empty."],
    },
    "test_cases": [{
        "title": "Email starts empty",
        "type": "Positive",
        "priority": "High",
        "objective": "The Email field is empty when the page opens.",
        "element_ids": ["E1", "E2"],
        "preconditions": ["The login page is open."],
        "test_data": [],
        "steps": [{"action": "Open the login page", "expected_result": "Email is empty", "element_id": "E1"}],
        "final_expected_result": "The Email field is empty.",
    }],
}

# Every Phase 2 (method, path) the API exposes. A new route, especially one that
# could mutate a version outside the gates, must be added here deliberately.
PHASE2_ROUTES = {
    ("POST", "/sessions/{session_id}/code/generate"),
    ("POST", "/sessions/{session_id}/code/revise"),
    ("POST", "/sessions/{session_id}/code/versions/{version_number}/edit"),
    ("POST", "/sessions/{session_id}/code/versions/{version_number}/approve"),
    ("POST", "/sessions/{session_id}/executions"),
    ("GET", "/sessions/{session_id}/executions"),
    ("GET", "/sessions/{session_id}/executions/{run_id}"),
    ("POST", "/sessions/{session_id}/maintenance/rescan"),
    ("GET", "/sessions/{session_id}/maintenance/{report_id}"),
    ("POST", "/sessions/{session_id}/maintenance/{report_id}/clarify"),
    ("POST", "/sessions/{session_id}/maintenance/{report_id}/decision"),
    ("GET", "/sessions/{session_id}/artifacts/{artifact_type}/versions"),
    ("GET", "/sessions/{session_id}/artifacts/{artifact_type}/versions/{version_number}"),
    ("GET", "/sessions/{session_id}/artifacts/{artifact_type}/diff"),
    ("POST", "/sessions/{session_id}/artifacts/{artifact_type}/versions/{version_number}/restore"),
    ("POST", "/sessions/{session_id}/artifacts/{artifact_type}/versions/{version_number}/approve"),
    ("GET", "/sessions/{session_id}/suites"),
}
PHASE2_PREFIXES = ("/code", "/executions", "/maintenance", "/artifacts", "/suites")


def iter_endpoints(routes):
    """All concrete routes, including hidden ones (include_in_schema=False).

    FastAPI >= 0.165 wraps included routers lazily; older versions list routes directly.
    """
    for route in routes:
        nested = getattr(route, "original_router", None)
        if nested is not None:
            yield from iter_endpoints(nested.routes)
        else:
            yield route


async def fake_planner(system, prompt, schema, validate, save_usage, **kwargs):
    """Stands in for the LLM: returns a fixed plan but keeps validation + usage recording."""
    reply = DesignReply.model_validate(PLANNER_REPLY)
    validate(reply)
    usage = ModelUsage(model="qwen3:8b", provider="Ollama", total_tokens=900, response_time_ms=4200)
    save_usage(usage)
    return reply, usage


async def fake_coder(**kwargs):
    kwargs["save_usage"](ModelUsage(model="qwen2.5-coder", total_tokens=1500, response_time_ms=7000))
    return VALID


class Phase2IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.repo = SessionRepository(Path(self.folder.name) / "integration.db")
        self.runner = FakeRunner(ELEMENTS)
        self.worker = FakeWorker()
        self.engine = FakeEngine()

        # No lifespan: the real app is used without launching Playwright.
        app.state.repository = self.repo
        app.state.inspection_runner = self.runner
        self.client = TestClient(app)

        self.fakes = ExitStack()
        for target, replacement in (
            ("backend.app.workflow.call_model", fake_planner),
            ("backend.app.agents.code_graph.generate_pom_code", fake_coder),
            ("backend.app.routes.executions.execute_approved_code", self.worker),
            ("backend.app.maintenance.repair_service.analyze_rescan_for_maintenance", self.engine.analyze),
        ):
            self.fakes.enter_context(patch(target, new=replacement))

    def tearDown(self):
        self.fakes.close()
        self.client.close()
        self.repo.close()
        del app.state.repository
        del app.state.inspection_runner
        self.folder.cleanup()

    # -- helpers ------------------------------------------------------------

    def ok(self, response, code=200):
        self.assertEqual(response.status_code, code, response.text)
        return response.json()

    def post(self, path, body=None):
        return self.client.post(path, json=body or {})

    def run_code(self, sid, version_id):
        return self.post(f"/sessions/{sid}/executions", {"code_version_id": version_id})

    def assert_blocked(self, sid, version_id):
        calls_before = len(self.worker.calls)
        self.assertEqual(self.run_code(sid, version_id).status_code, 409)
        self.assertEqual(len(self.worker.calls), calls_before, "Worker started despite the gate.")

    def approve(self, sid, number):
        return self.ok(self.post(f"/sessions/{sid}/code/versions/{number}/approve", {"decision": "approve"}))

    def session_with_approved_plan(self):
        sid = self.ok(self.post("/sessions"), 201)["session_id"]
        inspection, plan_version_id = self.approve_goal(sid, "The login form starts empty.")
        return sid, inspection, plan_version_id

    def approve_goal(self, sid, goal):
        """Inspect the v1 page, scope a goal, design and approve its cases."""
        inspection = self.ok(self.post("/inspections", {"session_id": sid, "url": V1_URL}), 201)
        self.ok(self.post(f"/sessions/{sid}/scope", {
            "inspection_id": inspection["inspection_id"],
            "selected_element_ids": ["E1", "E2"],
            "testing_goal": goal,
        }))
        designed = self.ok(self.post(f"/sessions/{sid}/assistant", {"action": "design"}))
        self.assertEqual(designed["status"], "TEST_CASES_READY")
        workflow = designed["workflow"]
        approved = self.ok(self.post(f"/sessions/{sid}/assistant", {
            "action": "approve_cases",
            "revision": workflow["revision"],
            "approved_cases": workflow["cases"],
        }))
        return inspection, approved["plan_version_id"]

    # -- the full demonstration flow ----------------------------------------

    def test_full_flow_enforces_every_gate(self):
        sid, inspection, plan_id = self.session_with_approved_plan()
        plan = self.ok(self.client.get(f"/sessions/{sid}/artifacts/test_plan/versions/1"))
        self.assertEqual(plan["version_id"], plan_id)
        self.assertEqual(plan["approval_status"], "approved")
        self.assertIn("An Email field and a Sign In button are visible.", plan["canonical_text"])

        # Generate -> pending -> cannot run -> approve -> runs.
        v1 = self.ok(self.post(f"/sessions/{sid}/code/generate", {"plan_version_id": plan_id}))
        self.assertEqual((v1["version_number"], v1["approval_status"]), (1, "pending_review"))
        self.assertTrue(v1["validation"]["passed"], v1["validation"])
        self.assert_blocked(sid, v1["version_id"])
        self.approve(sid, 1)
        self.ok(self.run_code(sid, v1["version_id"]))
        self.assertEqual(self.worker.calls[-1]["target_url"], V1_URL)

        # Manual edit -> new pending v2; v1 keeps its own approval.
        v2 = self.ok(self.post(f"/sessions/{sid}/code/versions/1/edit", {
            "page_object_code": VALID.page_object_code, "test_spec_code": STRONGER_SPEC,
        }))
        self.assertEqual((v2["version_number"], v2["source_action"]), (2, "human_edit"))
        self.assert_blocked(sid, v2["version_id"])
        self.ok(self.run_code(sid, v1["version_id"]))

        # Restore v1 -> new pending head v3, needs its own approval.
        v3 = self.ok(self.post(f"/sessions/{sid}/artifacts/playwright_code/versions/1/restore"))
        self.assertEqual((v3["version_number"], v3["source_action"]), (3, "restored"))
        self.assertEqual(v3["restored_from_version_id"], v1["version_id"])
        self.assert_blocked(sid, v3["version_id"])
        self.approve(sid, 3)
        self.ok(self.run_code(sid, v3["version_id"]))

        # Site changed -> rescan -> approve repair -> still blocked -> approve -> runs on v2 site.
        self.runner.elements = RESCAN_ELEMENTS
        report = self.ok(self.post(f"/sessions/{sid}/maintenance/rescan",
                                   {"code_version_id": v3["version_id"], "url": V2_URL}))
        self.assertEqual(report["status"], "proposal_ready")
        self.assertTrue(report["proposed_validation"]["passed"], report["proposed_validation"])
        applied = self.ok(self.post(f"/sessions/{sid}/maintenance/{report['report_id']}/decision",
                                    {"decision": "approve_repair"}))
        v4_id = applied["applied_code_version_id"]
        self.assert_blocked(sid, v4_id)
        self.approve(sid, 4)
        self.ok(self.run_code(sid, v4_id))
        self.assertEqual(self.worker.calls[-1]["target_url"], V2_URL)

        # Tester scope was never disturbed by the rescan.
        session = self.ok(self.client.get(f"/sessions/{sid}"))
        self.assertEqual(session["inspection_id"], inspection["inspection_id"])
        self.assertEqual(session["selected_element_ids"], ["E1", "E2"])

        # History shows the whole lineage.
        history = self.ok(self.client.get(f"/sessions/{sid}/artifacts/playwright_code/versions"))
        self.assertEqual(
            [(v["version_number"], v["source_action"], v["approval_status"]) for v in history],
            [(4, "maintenance_repair", "approved"), (3, "restored", "approved"),
             (2, "human_edit", "pending_review"), (1, "ai_generated", "approved")],
        )
        diff = self.ok(self.client.get(f"/sessions/{sid}/artifacts/playwright_code/diff",
                                       params={"from_version": 3, "to_version": 4}))
        self.assertIn("email-input", diff["unified_diff"])

        # Telemetry: model and browser time reported separately.
        usage = self.ok(self.client.get(f"/sessions/{sid}/usage"))
        self.assertEqual(len([c for c in usage["calls"] if c["purpose"] == "test_cases"]), 1)
        coder = [c for c in usage["calls"] if c["agent_role"] == "coder"]
        self.assertEqual([c["artifact_version_id"] for c in coder], [v1["version_id"]])
        self.assertEqual(usage["execution"]["run_count"], len(self.worker.calls))
        self.assertEqual(usage["summary"]["average_response_time_ms"], (4200 + 7000) / 2)

    def test_two_goals_on_one_page_keep_separate_lineages(self):
        sid, _, login_plan = self.session_with_approved_plan()
        _, search_plan = self.approve_goal(sid, "Search returns matching products.")
        _, login_plan_v2 = self.approve_goal(sid, "  the LOGIN form starts empty. ")

        suites = self.ok(self.client.get(f"/sessions/{sid}/suites"))
        self.assertEqual([(s["name"], s["latest_plan_version"]) for s in suites], [
            ("The login form starts empty.", 2),
            ("Search returns matching products.", 1),
        ])
        login_suite, search_suite = (s["suite_id"] for s in suites)

        plans = self.ok(self.client.get(f"/sessions/{sid}/artifacts/test_plan/versions",
                                        params={"suite_id": login_suite}))
        self.assertEqual([p["version_id"] for p in plans], [login_plan_v2, login_plan])
        self.assertEqual(plans[0]["parent_version_id"], login_plan)

        search = self.ok(self.client.get(f"/sessions/{sid}/artifacts/test_plan/versions/1",
                                         params={"suite_id": search_suite}))
        self.assertEqual(search["version_id"], search_plan)
        self.assertIsNone(search["parent_version_id"])

        # Code follows its plan's suite, and a number alone is now ambiguous.
        code = self.ok(self.post(f"/sessions/{sid}/code/generate", {"plan_version_id": search_plan}))
        self.assertEqual((code["suite_id"], code["version_number"]), (search_suite, 1))
        self.assertEqual(self.approve_status(sid, 1), 422)
        self.ok(self.client.post(f"/sessions/{sid}/code/versions/1/approve",
                                 params={"suite_id": search_suite}, json={"decision": "approve"}))
        self.ok(self.run_code(sid, code["version_id"]))

    def approve_status(self, sid, number):
        return self.post(f"/sessions/{sid}/code/versions/{number}/approve", {"decision": "approve"}).status_code

    # -- bypass attempts ----------------------------------------------------

    def test_forged_approval_or_validation_in_request_bodies_is_ignored(self):
        sid, _, plan_id = self.session_with_approved_plan()
        forged = {"approval_status": "approved", "approved_at": "2026-01-01T00:00:00Z",
                  "validation": {"passed": True, "syntax_ok": True, "security_ok": True,
                                 "pom_structure_ok": True, "locators_verified": True}}

        v1 = self.ok(self.post(f"/sessions/{sid}/code/generate", {"plan_version_id": plan_id, **forged}))
        self.assertEqual(v1["approval_status"], "pending_review")
        self.assert_blocked(sid, v1["version_id"])

        broken = self.ok(self.post(f"/sessions/{sid}/code/versions/1/edit", {
            "page_object_code": "class Broken(:\n", "test_spec_code": STRONGER_SPEC, **forged,
        }))
        self.assertEqual(broken["approval_status"], "pending_review")
        self.assertFalse(broken["validation"]["passed"], "Validation must be computed server-side.")

        restored = self.ok(self.post(
            f"/sessions/{sid}/artifacts/playwright_code/versions/1/restore", forged,
        ))
        self.assertEqual(restored["approval_status"], "pending_review")

    def test_both_approve_routes_share_one_gate(self):
        sid, _, plan_id = self.session_with_approved_plan()
        self.ok(self.post(f"/sessions/{sid}/code/generate", {"plan_version_id": plan_id}))
        self.ok(self.post(f"/sessions/{sid}/code/versions/1/edit", {
            "page_object_code": VALID.page_object_code,
            "test_spec_code": STRONGER_SPEC + "import os\n",
        }))
        for path in (f"/sessions/{sid}/code/versions/2/approve",
                     f"/sessions/{sid}/artifacts/playwright_code/versions/2/approve"):
            self.assertEqual(self.post(path, {"decision": "approve"}).status_code, 409, path)

    def test_route_inventory_has_no_hidden_mutation_paths(self):
        exposed = {
            (method, route.path)
            for route in iter_endpoints(app.routes)
            for method in (getattr(route, "methods", None) or set()) - {"HEAD", "OPTIONS"}
            if any(prefix in route.path for prefix in PHASE2_PREFIXES)
        }
        self.assertEqual(exposed, PHASE2_ROUTES)

        sid, _, plan_id = self.session_with_approved_plan()
        self.ok(self.post(f"/sessions/{sid}/code/generate", {"plan_version_id": plan_id}))
        version_path = f"/sessions/{sid}/artifacts/playwright_code/versions/1"
        for method in ("PUT", "PATCH", "DELETE"):
            self.assertEqual(self.client.request(method, version_path, json={}).status_code, 405, method)

    def test_ids_from_another_session_are_never_accepted(self):
        sid_a, _, plan_a = self.session_with_approved_plan()
        sid_b, _, _ = self.session_with_approved_plan()

        v1_a = self.ok(self.post(f"/sessions/{sid_a}/code/generate", {"plan_version_id": plan_a}))
        self.approve(sid_a, 1)
        run_a = self.ok(self.run_code(sid_a, v1_a["version_id"]))
        report_a = self.ok(self.post(f"/sessions/{sid_a}/maintenance/rescan", {"code_version_id": v1_a["version_id"]}))

        attempts = [
            self.post(f"/sessions/{sid_b}/code/generate", {"plan_version_id": plan_a}),
            self.run_code(sid_b, v1_a["version_id"]),
            self.post(f"/sessions/{sid_b}/code/revise", {"code_version_id": v1_a["version_id"], "feedback": "x"}),
            self.client.get(f"/sessions/{sid_b}/executions/{run_a['run_id']}"),
            self.post(f"/sessions/{sid_b}/maintenance/{report_a['report_id']}/decision",
                      {"decision": "approve_repair"}),
            self.post(f"/sessions/{sid_b}/maintenance/rescan", {"code_version_id": v1_a["version_id"]}),
        ]
        self.assertEqual([r.status_code for r in attempts], [404] * len(attempts))


if __name__ == "__main__":
    unittest.main()
