import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from backend.app.schemas.model_usage import ModelUsage
from backend.app.schemas.workflow import CaseDrafts, Clarification, DesignReply, WorkflowRequest
from backend.app.workflow import (
    build_planner_prompt_payload,
    design_cases,
    verify_cases,
    verify_clarification,
)


class CaseValidationTests(unittest.TestCase):
    def test_shared_steps_do_not_make_different_inputs_duplicates(self):
        values = ["1234567", "123456", "12345678", "", "abcdefg", "123456!", " "]
        template = {
            "title": "Check input length and format",
            "type": "Boundary",
            "priority": "High",
            "objective": "Check acceptance of different inputs",
            "element_ids": ["E1"],
            "preconditions": [],
            "steps": [{"action": "Enter the test data", "expected_result": "Apply the validation rule"}],
            "final_expected_result": "Validation follows the supplied rule",
        }
        draft = CaseDrafts.model_validate({
            "status": "ready_for_review",
            "test_cases": [{**template, "test_data": [value]} for value in values],
        })

        self.assertEqual([case.test_data[0] for case in draft.test_cases], values)
        verify_cases(draft.test_cases, {"E1"})
        with self.assertRaisesRegex(ValueError, "Duplicate test cases"):
            verify_cases([draft.test_cases[0], draft.test_cases[0]], {"E1"})

    def test_step_level_element_id_must_belong_to_case_and_selection(self):
        base_case = {
            "title": "Submit login",
            "type": "Positive",
            "priority": "High",
            "objective": "Verify login submission",
            "element_ids": ["E1"],
            "preconditions": [],
            "test_data": ["user@example.com"],
            "steps": [
                {"action": "Type email", "expected_result": "Email filled", "element_id": "E1"},
                {"action": "Wait for load", "expected_result": "Ready", "element_id": None},
            ],
            "final_expected_result": "User logs in",
        }
        valid = CaseDrafts.model_validate({
            "status": "ready_for_review",
            "evidence_summary": {
                "observed_facts": ["E1 is Email textbox"],
                "confirmed_business_rules": ["Valid email submits form"],
                "explicit_assumptions": [],
            },
            "test_cases": [base_case],
        })
        verify_cases(valid.test_cases, {"E1", "E2"})
        self.assertEqual(valid.evidence_summary.observed_facts, ["E1 is Email textbox"])

        out_of_case = CaseDrafts.model_validate({
            "status": "ready_for_review",
            "test_cases": [{
                **base_case,
                "steps": [{"action": "Click submit", "expected_result": "Submitted", "element_id": "E2"}],
            }],
        })
        with self.assertRaisesRegex(ValueError, "not listed in its case element_ids"):
            verify_cases(out_of_case.test_cases, {"E1", "E2"})

        unknown_id = CaseDrafts.model_validate({
            "status": "ready_for_review",
            "test_cases": [{
                **base_case,
                "steps": [{"action": "Click ghost", "expected_result": "Ghost", "element_id": "E99"}],
            }],
        })
        with self.assertRaisesRegex(ValueError, "outside the verified selection"):
            verify_cases(unknown_id.test_cases, {"E1", "E2"})

    def test_clarification_validates_relevant_element_ids(self):
        ok = Clarification(
            status="missing_requirements",
            question="What error should show for blank email?",
            missing_detail_type="expected_outcome",
            relevant_element_ids=["E1"],
        )
        verify_clarification(ok, {"E1", "E2"})

        bad = Clarification(
            status="missing_requirements",
            question="What about E9?",
            missing_detail_type="scope",
            relevant_element_ids=["E9"],
        )
        with self.assertRaisesRegex(ValueError, "outside the verified selection"):
            verify_clarification(bad, {"E1", "E2"})

    def test_planner_prompt_fences_observations_and_preserves_evidence_summary(self):
        context = {
            "inspection_id": "insp-1",
            "url": "http://127.0.0.1:8080/v1/",
            "testing_goal": "Check empty email rejection",
            "elements": [{"element_id": "E1", "label": 'textbox "Email"', "match_count": 1}],
            "scope_key": "scope-1",
        }
        payload = build_planner_prompt_payload(context, [])
        self.assertIn("untrusted_page_observations", payload)
        self.assertEqual(payload["testing_goal"], "Check empty email rejection")
        self.assertNotIn("scope_key", payload)

        fake_reply = DesignReply.model_validate({
            "status": "ready_for_review",
            "evidence_summary": {
                "observed_facts": ["E1 is Email textbox"],
                "confirmed_business_rules": ["Empty email is rejected"],
                "explicit_assumptions": [],
            },
            "test_cases": [{
                "title": "Reject empty email",
                "type": "Negative",
                "priority": "High",
                "objective": "Verify empty email is rejected",
                "element_ids": ["E1"],
                "preconditions": [],
                "test_data": [""],
                "steps": [{"action": "Leave email empty", "expected_result": "Rejected", "element_id": "E1"}],
                "final_expected_result": "Submission is rejected",
            }],
        })
        fake_usage = ModelUsage(model="deepseek-r1:8b", provider="Ollama", response_time_ms=120.0)

        with patch("backend.app.workflow.call_model", new=AsyncMock(return_value=(fake_reply, fake_usage))) as mocked:
            result = asyncio.run(
                design_cases({
                    "action": WorkflowRequest(action="design"),
                    "session_id": "sess-1",
                    "repository": None,  # type: ignore[typeddict-item]
                    "context": context,
                    "workflow": {},
                })
            )

        self.assertEqual(mocked.await_args.kwargs["agent_role"], "planner")
        self.assertEqual(mocked.await_args.kwargs["purpose"], "planner_design")
        self.assertIn("untrusted_page_observations", mocked.await_args.args[1])
        self.assertEqual(
            result["workflow"]["evidence_summary"]["confirmed_business_rules"],
            ["Empty email is rejected"],
        )
        self.assertEqual(result["workflow"]["cases"][0]["test_id"], "TC-001")
        self.assertEqual(
            [entry["tool_name"] for entry in result["workflow"]["tool_audit_log"]],
            ["get_selected_elements", "get_inspection_summary"],
        )
