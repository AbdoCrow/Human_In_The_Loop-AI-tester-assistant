"""Approving test cases creates an approved, snapshot-backed test_plan version."""

import asyncio
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from backend.app.persistence import SessionRepository
from backend.app.routes.assistant import selected_context, update_workflow
from backend.app.schemas.inspection import InspectionResponse
from backend.app.schemas.workflow import TestCase as WorkflowTestCase, WorkflowRequest


CASE = {
    "test_id": "TC-001",
    "title": "Valid login",
    "type": "Positive",
    "priority": "High",
    "objective": "User can log in",
    "element_ids": ["E1"],
    "preconditions": ["On the login page"],
    "test_data": ["user=demo"],
    "steps": [{"action": "Click Login", "expected_result": "Dashboard opens", "element_id": "E1"}],
    "final_expected_result": "Dashboard is visible",
}

EVIDENCE = {
    "observed_facts": ["Login button is visible"],
    "confirmed_business_rules": ["Demo user may log in"],
    "explicit_assumptions": [],
}


def make_inspection(scroll_y: float = 0) -> InspectionResponse:
    return InspectionResponse(
        inspection_id="i1",
        url="http://127.0.0.1:8000/v1",
        inspected_at=datetime.now(timezone.utc),
        elements=[{
            "element_id": "E1",
            "label": "button Login",
            "role": "button",
            "locator": "get_by_role('button', name='Login')",
            "locator_strategy": {"kind": "role", "role": "button", "name": "Login"},
            "match_count": 1,
        }],
        preview={
            "image_base64": "abc", "viewport_width": 10, "viewport_height": 10,
            "scroll_x": 0, "scroll_y": scroll_y, "page_width": 10, "page_height": 100,
        },
    )


class PlanVersioningRouteTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.repo = SessionRepository(Path(self.folder.name) / "test.db")
        self.repo.create_session("s1")
        self.repo.add_inspection("s1", make_inspection())
        self.repo.update_session_state("s1", "i1", ["E1"], "Login works")
        self.request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(repository=self.repo)))

    def tearDown(self):
        self.repo.close()
        self.folder.cleanup()

    def seed_case_review(self, revision: int) -> None:
        session = self.repo.get_session("s1")
        context = selected_context(session, session.inspections[0])
        self.repo.save_workflow("s1", "i1", {
            "context": context,
            "stage": "case_review",
            "revision": revision,
            "inspection_id": "i1",
            "question": None,
            "evidence_summary": EVIDENCE,
            "answers": [],
            "cases": [CASE],
            "approved_ids": [],
            "content": "1 test case(s) ready for review.",
        })

    def approve(self, revision: int, cases: list[dict]) -> dict:
        payload = WorkflowRequest(
            action="approve_cases",
            revision=revision,
            approved_cases=[WorkflowTestCase(**case) for case in cases],
        )
        return asyncio.run(update_workflow("s1", payload, self.request))

    def test_approval_creates_approved_plan_version_with_frozen_snapshot(self):
        self.seed_case_review(revision=1)
        response = self.approve(1, [CASE])

        version_id = response["plan_version_id"]
        self.assertIsNotNone(version_id)
        self.assertEqual(response["workflow"]["plan_version_id"], version_id)

        plan = self.repo.get_artifact_version_by_id("s1", version_id)
        self.assertEqual(plan.artifact_type, "test_plan")
        self.assertEqual(plan.approval_status, "approved")
        self.assertIsNotNone(plan.approved_at)
        self.assertEqual(plan.source_action, "ai_generated")
        self.assertEqual([c["test_id"] for c in plan.content["test_cases"]], ["TC-001"])
        self.assertEqual(plan.content["evidence_summary"]["confirmed_business_rules"], ["Demo user may log in"])
        self.assertEqual(plan.content["element_ids"], ["E1"])
        self.assertIn("## TC-001: Valid login", plan.canonical_text)

        # Evidence stays frozen even if the live preview is scrolled afterwards.
        self.repo.replace_inspection("s1", make_inspection(scroll_y=80))
        snapshot = self.repo.get_snapshot("s1", plan.snapshot_id)
        self.assertEqual(snapshot.inspection.preview.scroll_y, 0)

        # The stored workflow points at the version so a reload still finds it.
        self.assertEqual(self.repo.get_workflow("s1", "i1")["plan_version_id"], version_id)

    def test_edited_cases_are_recorded_as_human_edit(self):
        self.seed_case_review(revision=1)
        edited = {**CASE, "title": "Valid login with demo user"}
        response = self.approve(1, [edited])

        plan = self.repo.get_artifact_version_by_id("s1", response["plan_version_id"])
        self.assertEqual(plan.source_action, "human_edit")
        self.assertEqual(plan.content["test_cases"][0]["title"], "Valid login with demo user")

    def test_rejecting_all_cases_creates_no_version(self):
        self.seed_case_review(revision=1)
        response = self.approve(1, [])

        self.assertIsNone(response["plan_version_id"])
        self.assertEqual(self.repo.list_artifact_versions("s1", "test_plan"), [])

    def test_second_approval_chains_to_previous_plan(self):
        self.seed_case_review(revision=1)
        first = self.approve(1, [CASE])["plan_version_id"]
        self.seed_case_review(revision=5)
        second = self.approve(5, [CASE])["plan_version_id"]

        plan = self.repo.get_artifact_version_by_id("s1", second)
        self.assertEqual(plan.version_number, 2)
        self.assertEqual(plan.parent_version_id, first)


if __name__ == "__main__":
    unittest.main()