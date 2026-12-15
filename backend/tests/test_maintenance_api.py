"""HTTP tests for rescan, ambiguity clarification and the separate repair / rerun gates.

Member 2's engine and the Playwright runner are faked. The real 4-layer validator
(strict Assertion Integrity mode), diffing, storage and the Step 9 run gate run.
"""

import unittest
from unittest.mock import patch

from backend.app.routes.code import router as code_router
from backend.app.routes.executions import router as executions_router
from backend.app.routes.maintenance import router as maintenance_router
from backend.app.schemas.artifacts import ValidationReport
from backend.app.schemas.maintenance import (
    CandidateEvidence,
    LocatorDiffItem,
    MaintenanceReportResponse,
)
from backend.tests.phase2_fixtures import Phase2Env
from backend.tests.test_code_api import ELEMENTS, LOGIN_PLAN, VALID, WEAKENED_SPEC
from backend.tests.test_executions_api import FakeWorker


ENGINE = "backend.app.maintenance.repair_service"

RESCAN_ELEMENTS = [
    {
        "element_id": "R1",
        "label": 'textbox "Email"',
        "role": "textbox",
        "locator": "get_by_test_id('email-input')",
        "locator_strategy": {"kind": "testid", "value": "email-input"},
        "match_count": 1,
    },
    {
        "element_id": "R2",
        "label": 'button "Sign In"',
        "role": "button",
        "locator": "get_by_role('button', name='Sign In')",
        "locator_strategy": {"kind": "role", "role": "button", "name": "Sign In"},
        "match_count": 1,
    },
    {
        "element_id": "R3",
        "label": 'button "Sign In Now"',
        "role": "button",
        "locator": "get_by_role('button', name='Sign In Now')",
        "locator_strategy": {"kind": "role", "role": "button", "name": "Sign In Now"},
        "match_count": 1,
    },
]

REPAIRED = VALID.model_copy(update={
    "page_object_code": VALID.page_object_code.replace("login-email", "email-input"),
    "element_bindings": {"email_textbox": "R1", "sign_in_button": "R2"},
    "change_summary": "email testid renamed",
})

WEAKENED_REPAIR = REPAIRED.model_copy(update={"test_spec_code": WEAKENED_SPEC})

CLEAR_ITEM = LocatorDiffItem(
    baseline_element_id="E1",
    pom_property_name="email_textbox",
    old_label='textbox "Email"',
    old_locator='page.get_by_test_id("login-email")',
    affected_test_ids=["TC-001"],
    status="locator_changed_clear",
)

AMBIGUOUS_ITEM = LocatorDiffItem(
    baseline_element_id="E2",
    pom_property_name="sign_in_button",
    old_label='button "Sign In"',
    old_locator='page.get_by_role("button", name="Sign In", exact=True)',
    affected_test_ids=["TC-001"],
    status="ambiguous",
    candidates=[
        CandidateEvidence(rescan_element_id="R2", label='button "Sign In"', match_count=1, total_score=0.81),
        CandidateEvidence(rescan_element_id="R3", label='button "Sign In Now"', match_count=1, total_score=0.79),
    ],
    score_margin=0.02,
)

ENGINE_CLAIMS_PASSED = ValidationReport(
    passed=True, syntax_ok=True, security_ok=True, pom_structure_ok=True, locators_verified=True,
)


class FakeRunner:
    def __init__(self, elements):
        self.elements = elements
        self.urls: list[str] = []

    async def inspect(self, url, inspection_id=None):
        self.urls.append(url)
        return {
            "url": url,
            "elements": self.elements,
            "preview": {
                "image_base64": "abc", "viewport_width": 10, "viewport_height": 10,
                "scroll_x": 0, "scroll_y": 0, "page_width": 10, "page_height": 100,
            },
        }


class FakeEngine:
    """Stands in for Member 2's repair_service; returns reports bound to the request."""

    def __init__(self, status="proposal_ready", proposed=REPAIRED, items=(CLEAR_ITEM,), **tamper):
        self.status = status
        self.proposed = proposed
        self.items = list(items)
        self.tamper = tamper
        self.analyze_calls: list[dict] = []
        self.resolve_calls: list[dict] = []

    async def analyze(self, **kw) -> MaintenanceReportResponse:
        self.analyze_calls.append(kw)
        ready = self.status == "proposal_ready"
        return MaintenanceReportResponse(
            report_id="m1",
            session_id=kw["session_id"],
            baseline_snapshot_id=kw["baseline_snapshot_id"],
            rescan_inspection_id=kw["rescan_inspection_id"],
            code_version_id=kw["code_version_id"],
            status=self.status,
            created_at="2026-12-14T10:00:00+00:00",
            diff_items=self.items,
            clarification_question="Which button is Sign In now?" if self.status == "clarification_required" else None,
            proposed_code=self.proposed if ready else None,
            # The server must ignore this and validate the proposal itself.
            proposed_validation=ENGINE_CLAIMS_PASSED if ready else None,
            proposed_unified_diff="engine diff (ignored)" if ready else None,
        ).model_copy(update=self.tamper)

    async def resolve(self, **kw) -> MaintenanceReportResponse:
        self.resolve_calls.append(kw)
        return kw["existing_report"].model_copy(update={
            "status": "proposal_ready",
            "proposed_code": self.proposed,
            "proposed_validation": ENGINE_CLAIMS_PASSED,
        })


class MaintenanceApiTests(unittest.TestCase):
    def setUp(self):
        self.env = Phase2Env(maintenance_router, executions_router, code_router)
        self.env.seed_session("s1", elements=ELEMENTS)
        self.env.seed_session("s2", elements=ELEMENTS)
        self.runner = FakeRunner(RESCAN_ELEMENTS)
        self.env.app.state.inspection_runner = self.runner
        self.client = self.env.client

        self.plan = self.env.save_version(artifact_type="test_plan", content=LOGIN_PLAN, approval_status="approved")
        content = {**VALID.model_dump(), "plan_version_id": self.plan.version_id}
        self.v1 = self.env.approve("s1", self.env.save_version(content=content))

    def tearDown(self):
        self.env.close()

    def rescan(self, engine=None, version_id=None, session_id="s1", **body):
        engine = engine or FakeEngine()
        with patch(f"{ENGINE}.analyze_rescan_for_maintenance", new=engine.analyze):
            response = self.client.post(
                f"/sessions/{session_id}/maintenance/rescan",
                json={"code_version_id": version_id or self.v1.version_id, **body},
            )
        return response, engine

    def clarify(self, selections, engine=None):
        engine = engine or FakeEngine()
        with patch(f"{ENGINE}.resolve_maintenance_clarification", new=engine.resolve):
            response = self.client.post("/sessions/s1/maintenance/m1/clarify", json={"selections": selections})
        return response, engine

    def decide(self, decision, report_id="m1"):
        return self.client.post(f"/sessions/s1/maintenance/{report_id}/decision", json={"decision": decision})

    # -- rescan -------------------------------------------------------------

    def test_clean_rescan_keeps_tester_scope_and_freezes_rescan_evidence(self):
        response, engine = self.rescan(FakeEngine(status="clean", items=()))
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual(report["status"], "clean")
        self.assertIsNotNone(report["rescan_snapshot_id"])

        call = engine.analyze_calls[0]
        self.assertEqual([e["element_id"] for e in call["baseline_elements"]], ["E1", "E2"])
        self.assertEqual([e["element_id"] for e in call["rescan_elements"]], ["R1", "R2", "R3"])
        self.assertEqual(call["affected_tests_by_element"], {"E1": ["TC-001"], "E2": ["TC-001"]})
        self.assertEqual(self.runner.urls, ["http://127.0.0.1:8000/v1"])

        session = self.env.repo.get_session("s1")
        self.assertEqual(session.inspection_id, "i-s1")
        self.assertEqual(session.selected_element_ids, ["E1"])
        self.assertEqual(session.testing_goal, "Login works")

        # A clean report is final.
        self.assertEqual(self.decide("approve_repair").status_code, 409)

    def test_rescan_url_override_is_validated(self):
        ok, _ = self.rescan(url="http://127.0.0.1:8000/v2")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.runner.urls[-1], "http://127.0.0.1:8000/v2")

        bad, engine = self.rescan(url="file:///etc/passwd")
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(engine.analyze_calls, [])

    def test_only_approved_code_of_this_session_can_be_maintained(self):
        pending = self.env.save_version(content=VALID.model_dump())
        self.assertEqual(self.rescan(version_id=pending.version_id)[0].status_code, 409)
        self.assertEqual(self.rescan(session_id="s2")[0].status_code, 404)
        self.assertEqual(self.runner.urls, [], "No browser capture before the gate passes.")

    def test_missing_engine_returns_503(self):
        with patch(f"{ENGINE}.analyze_rescan_for_maintenance", side_effect=NotImplementedError):
            response = self.client.post(
                "/sessions/s1/maintenance/rescan", json={"code_version_id": self.v1.version_id},
            )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.client.get("/sessions/s1/maintenance/m1").status_code, 404)

    def test_model_errors_during_rescan_map_to_502_and_503(self):
        from backend.app.model_adapter import ModelOutputError, OllamaError

        with patch(f"{ENGINE}.analyze_rescan_for_maintenance", side_effect=OllamaError("offline")):
            self.assertEqual(
                self.client.post("/sessions/s1/maintenance/rescan", json={"code_version_id": self.v1.version_id}).status_code,
                503,
            )
        with patch(f"{ENGINE}.analyze_rescan_for_maintenance", side_effect=ModelOutputError("bad json")):
            self.assertEqual(
                self.client.post("/sessions/s1/maintenance/rescan", json={"code_version_id": self.v1.version_id}).status_code,
                502,
            )

    def test_engine_cannot_rebind_report_or_skip_states(self):
        wrong_code, _ = self.rescan(FakeEngine(code_version_id="other"))
        self.assertEqual(wrong_code.status_code, 502)
        skipped, _ = self.rescan(FakeEngine(status="applied"))
        self.assertEqual(skipped.status_code, 502)

    # -- proposal verdict ---------------------------------------------------

    def test_server_validates_and_diffs_proposals_itself(self):
        report = self.rescan()[0].json()
        self.assertEqual(report["status"], "proposal_ready")
        self.assertTrue(report["proposed_validation"]["passed"], report["proposed_validation"])
        self.assertIn("+++ proposed_repair", report["proposed_unified_diff"])
        self.assertIn("email-input", report["proposed_unified_diff"])

    def test_engine_claiming_a_weakened_repair_passed_is_overruled(self):
        report = self.rescan(FakeEngine(proposed=WEAKENED_REPAIR))[0].json()
        self.assertFalse(report["proposed_validation"]["assertions_intact"])
        self.assertFalse(report["proposed_validation"]["passed"])

        self.assertEqual(self.decide("approve_repair").status_code, 409)
        self.assertEqual(len(self.env.repo.list_artifact_versions("s1", "playwright_code")), 1)

    # -- repair gate vs rerun gate ------------------------------------------

    def test_approved_repair_still_needs_its_own_approval_before_running(self):
        report = self.rescan()[0].json()
        applied = self.decide("approve_repair")
        self.assertEqual(applied.status_code, 200, applied.text)
        self.assertEqual(applied.json()["status"], "applied")

        v2 = self.env.repo.get_artifact_version_by_id("s1", applied.json()["applied_code_version_id"])
        self.assertEqual(v2.version_number, 2)
        self.assertEqual(v2.source_action, "maintenance_repair")
        self.assertEqual(v2.approval_status, "pending_review")
        self.assertEqual(v2.parent_version_id, self.v1.version_id)
        self.assertEqual(v2.snapshot_id, report["rescan_snapshot_id"])
        self.assertEqual(v2.inspection_id, report["rescan_inspection_id"])
        self.assertEqual(v2.content["plan_version_id"], self.plan.version_id)
        self.assertEqual(self.env.repo.get_artifact_version_by_id("s1", self.v1.version_id).approval_status, "approved")

        worker = FakeWorker()
        with patch("backend.app.routes.executions.execute_approved_code", new=worker):
            blocked = self.client.post("/sessions/s1/executions", json={"code_version_id": v2.version_id})
            self.assertEqual(blocked.status_code, 409, "Repair approval must not imply rerun approval.")
            self.assertEqual(worker.calls, [])

            approve = self.client.post("/sessions/s1/code/versions/2/approve", json={"decision": "approve"})
            self.assertEqual(approve.status_code, 200, approve.text)
            rerun = self.client.post("/sessions/s1/executions", json={"code_version_id": v2.version_id})
            self.assertEqual(rerun.status_code, 200, rerun.text)
            self.assertEqual(worker.calls[0]["target_url"], "http://127.0.0.1:8000/v1")

    def test_repair_decision_is_one_shot(self):
        self.rescan()
        self.assertEqual(self.decide("approve_repair").status_code, 200)
        self.assertEqual(self.decide("approve_repair").status_code, 409)
        self.assertEqual(self.decide("reject_repair").status_code, 409)
        self.assertEqual(len(self.env.repo.list_artifact_versions("s1", "playwright_code")), 2)

    def test_rejected_repair_leaves_code_untouched(self):
        self.rescan()
        rejected = self.decide("reject_repair")
        self.assertEqual(rejected.json()["status"], "rejected")
        self.assertIsNone(rejected.json()["applied_code_version_id"])
        self.assertEqual(len(self.env.repo.list_artifact_versions("s1", "playwright_code")), 1)
        self.assertEqual(self.decide("approve_repair").status_code, 409)

    # -- ambiguity resolver -------------------------------------------------

    def ambiguous_rescan(self):
        report = self.rescan(FakeEngine(status="clarification_required", items=(CLEAR_ITEM, AMBIGUOUS_ITEM)))[0].json()
        self.assertEqual(report["status"], "clarification_required")
        self.assertIsNone(report["proposed_code"])
        return report

    def test_selections_must_use_the_items_own_candidates(self):
        self.ambiguous_rescan()
        cases = [
            [{"baseline_element_id": "E2", "selected_rescan_element_id": "R1"}],  # not a candidate
            [{"baseline_element_id": "E1", "selected_rescan_element_id": "R1"}],  # not ambiguous
            [{"baseline_element_id": "E2"}],                                      # no choice, no guidance
            [{"baseline_element_id": "E2", "selected_rescan_element_id": "R2"},
             {"baseline_element_id": "E2", "selected_rescan_element_id": "R3"}],  # answered twice
            [],                                                                   # nothing answered
        ]
        for selections in cases:
            response, engine = self.clarify(selections)
            self.assertEqual(response.status_code, 422, selections)
            self.assertEqual(engine.resolve_calls, [])
        self.assertEqual(self.decide("approve_repair").status_code, 409, "Still awaiting clarification.")

    def test_valid_choice_produces_server_validated_proposal(self):
        self.ambiguous_rescan()
        response, engine = self.clarify([{"baseline_element_id": "E2", "selected_rescan_element_id": "R2"}])
        self.assertEqual(response.status_code, 200, response.text)

        report = response.json()
        self.assertEqual(report["status"], "proposal_ready")
        self.assertTrue(report["proposed_validation"]["passed"], report["proposed_validation"])
        self.assertEqual(engine.resolve_calls[0]["selections"][0].selected_rescan_element_id, "R2")
        self.assertEqual([e["element_id"] for e in engine.resolve_calls[0]["rescan_elements"]], ["R1", "R2", "R3"])

        # Already resolved: cannot be clarified again.
        self.assertEqual(self.clarify([{"baseline_element_id": "E2", "guidance": "x"}])[0].status_code, 409)
        self.assertEqual(self.decide("approve_repair").status_code, 200)

    def test_reports_are_scoped_to_their_session(self):
        self.rescan()
        self.assertEqual(self.client.get("/sessions/s1/maintenance/m1").status_code, 200)
        self.assertEqual(self.client.get("/sessions/s2/maintenance/m1").status_code, 404)
        self.assertEqual(
            self.client.post("/sessions/s2/maintenance/m1/decision", json={"decision": "approve_repair"}).status_code,
            404,
        )


if __name__ == "__main__":
    unittest.main()
