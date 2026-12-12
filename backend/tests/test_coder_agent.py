import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from backend.app.agents.coder import (
    _validate_safe_artifact_filenames,
    draft_ambiguity_clarification,
    generate_pom_code,
    propose_maintenance_repair,
    revise_pom_code,
)
from backend.app.schemas.artifacts import CodeArtifactPayload
from backend.app.schemas.maintenance import CandidateEvidence, LocatorDiffItem
from backend.app.schemas.model_usage import ModelUsage


FROZEN_ELEMENTS = [
    {
        "element_id": "E1",
        "label": 'textbox "Email"',
        "role": "textbox",
        "locator_strategy": {"kind": "testid", "value": "login-email"},
        "match_count": 1,
    },
    {
        "element_id": "E2",
        "label": 'button "Sign In"',
        "role": "button",
        "locator_strategy": {"kind": "role", "role": "button", "name": "Sign In"},
        "match_count": 1,
    },
]

SAMPLE_ARTIFACT = CodeArtifactPayload(
    page_object_filename="pages/login_page.py",
    page_object_code=(
        "from playwright.sync_api import Page\n\n"
        "class LoginPage:\n"
        "    def __init__(self, page: Page) -> None:\n"
        "        self.page = page\n"
        '        self.email_textbox = self.page.get_by_test_id("login-email")\n'
    ),
    test_spec_filename="tests/test_login.py",
    test_spec_code=(
        "from playwright.sync_api import Page, expect\n"
        "from pages.login_page import LoginPage\n\n"
        "def test_tc_001_email(page: Page) -> None:\n"
        "    lp = LoginPage(page)\n"
        "    expect(lp.email_textbox).to_be_visible()\n"
    ),
    element_bindings={"email_textbox": "E1"},
    change_summary="Initial POM",
)

FAKE_USAGE = ModelUsage(model="qwen3:8b", provider="Ollama", response_time_ms=80.0)


class CoderAgentStage6Tests(unittest.TestCase):
    def test_rejects_unsafe_artifact_filenames(self):
        bad = SAMPLE_ARTIFACT.model_copy(update={"page_object_filename": "../evil.py"})
        with self.assertRaisesRegex(ValueError, "safe relative .py path"):
            _validate_safe_artifact_filenames(bad)

        bad_ext = SAMPLE_ARTIFACT.model_copy(update={"test_spec_filename": "tests/test_login.sh"})
        with self.assertRaisesRegex(ValueError, "safe relative .py path"):
            _validate_safe_artifact_filenames(bad_ext)

    def test_generate_pom_code_builds_fenced_registry_and_multi_turn_retry(self):
        approved_cases = [{"test_id": "TC-001", "title": "Check email", "element_ids": ["E1"]}]
        with patch(
            "backend.app.agents.coder.call_model",
            new=AsyncMock(return_value=(SAMPLE_ARTIFACT, FAKE_USAGE)),
        ) as mocked:
            result = asyncio.run(
                generate_pom_code(
                    target_url="http://127.0.0.1:8080/v1/",
                    approved_cases=approved_cases,
                    confirmed_rules=[{"rule": "Email is visible"}],
                    frozen_elements=FROZEN_ELEMENTS,
                )
            )

        self.assertEqual(result.page_object_filename, "pages/login_page.py")
        self.assertEqual(mocked.await_args.kwargs["agent_role"], "coder")
        self.assertEqual(mocked.await_args.kwargs["purpose"], "coder_generate")
        self.assertIsNone(mocked.await_args.kwargs["messages"])
        sent_prompt = mocked.await_args.args[1]
        registry = sent_prompt["untrusted_page_observations"]["extra_page_data"]["verified_locator_registry"]
        self.assertEqual(list(registry.keys()), ["E1"])
        self.assertEqual(registry["E1"]["python_locator"], 'self.page.get_by_test_id("login-email")')

        # Retry with previous_attempt + validation_errors must switch to multi-turn history.
        with patch(
            "backend.app.agents.coder.call_model",
            new=AsyncMock(return_value=(SAMPLE_ARTIFACT, FAKE_USAGE)),
        ) as mocked_retry:
            asyncio.run(
                generate_pom_code(
                    target_url="http://127.0.0.1:8080/v1/",
                    approved_cases=approved_cases,
                    confirmed_rules=[],
                    frozen_elements=FROZEN_ELEMENTS,
                    previous_attempt=SAMPLE_ARTIFACT,
                    validation_errors=["Locator mismatch"],
                )
            )
        history = mocked_retry.await_args.kwargs["messages"]
        self.assertEqual([m["role"] for m in history], ["user", "assistant"])
        self.assertEqual(mocked_retry.await_args.args[1]["validation_errors"], ["Locator mismatch"])

    def test_revise_pom_code_fences_failure_context_and_passes_feedback(self):
        with patch(
            "backend.app.agents.coder.call_model",
            new=AsyncMock(return_value=(SAMPLE_ARTIFACT, FAKE_USAGE)),
        ) as mocked:
            asyncio.run(
                revise_pom_code(
                    current_code=SAMPLE_ARTIFACT,
                    feedback="Add an assertion that Email is enabled.",
                    frozen_elements=FROZEN_ELEMENTS,
                    failure_context={"traceback": "TimeoutError: waiting for selector"},
                    target_url="http://127.0.0.1:8080/v1/",
                )
            )

        self.assertEqual(mocked.await_args.kwargs["agent_role"], "coder")
        self.assertEqual(mocked.await_args.kwargs["purpose"], "coder_revise")
        sent_prompt = mocked.await_args.args[1]
        self.assertEqual(sent_prompt["feedback"], "Add an assertion that Email is enabled.")
        self.assertIn(
            "failure_context",
            sent_prompt["untrusted_page_observations"]["extra_page_data"],
        )

    def test_propose_maintenance_repair_compiles_rescan_locator_and_blocks_missing_candidate(self):
        rescan_elements = [
            {
                "element_id": "E10",
                "label": 'textbox "Email"',
                "role": "textbox",
                "locator_strategy": {"kind": "testid", "value": "account-email-field"},
                "match_count": 1,
            },
        ]
        change = LocatorDiffItem(
            baseline_element_id="E1",
            pom_property_name="email_textbox",
            old_label='textbox "Email"',
            old_locator='self.page.get_by_test_id("login-email")',
            affected_test_ids=["TC-001"],
            status="locator_changed_clear",
            recommended_candidate=CandidateEvidence(
                rescan_element_id="E10",
                label='textbox "Email"',
                role="textbox",
                match_count=1,
                total_score=0.91,
                evidence_notes=["label matches", "same form ancestor"],
            ),
        )

        with patch(
            "backend.app.agents.coder.call_model",
            new=AsyncMock(return_value=(SAMPLE_ARTIFACT, FAKE_USAGE)),
        ) as mocked:
            asyncio.run(
                propose_maintenance_repair(
                    current_code=SAMPLE_ARTIFACT,
                    confirmed_changes=[change],
                    rescan_elements=rescan_elements,
                    target_url="http://127.0.0.1:8080/v2/",
                )
            )

        self.assertEqual(mocked.await_args.kwargs["purpose"], "maintenance_repair")
        replacements = mocked.await_args.args[1]["locator_replacements"]
        self.assertEqual(
            replacements[0]["new_python_locator"],
            'self.page.get_by_test_id("account-email-field")',
        )

        # Unchanged properties whose rescan IDs shifted (e.g. demo_site/v1 -> v2) must be preserved.
        two_prop_artifact = SAMPLE_ARTIFACT.model_copy(
            update={
                "page_object_code": (
                    SAMPLE_ARTIFACT.page_object_code
                    + '        self.sign_in_button = self.page.get_by_role("button", name="Sign In", exact=True)\n'
                ),
                "element_bindings": {"email_textbox": "E1", "sign_in_button": "E2"},
            }
        )
        rescan_with_shifted_unchanged = [
            rescan_elements[0],
            {
                "element_id": "E11",
                "label": 'button "Sign In"',
                "role": "button",
                "locator_strategy": {"kind": "role", "role": "button", "name": "Sign In"},
                "match_count": 1,
            },
        ]
        with patch(
            "backend.app.agents.coder.call_model",
            new=AsyncMock(return_value=(two_prop_artifact, FAKE_USAGE)),
        ) as mocked2:
            asyncio.run(
                propose_maintenance_repair(
                    current_code=two_prop_artifact,
                    confirmed_changes=[change],
                    rescan_elements=rescan_with_shifted_unchanged,
                    target_url="http://127.0.0.1:8080/v2/",
                )
            )
        unchanged = mocked2.await_args.args[1]["unchanged_bindings"]
        self.assertEqual(len(unchanged), 1)
        self.assertEqual(unchanged[0]["pom_property_name"], "sign_in_button")
        self.assertEqual(unchanged[0]["rescan_element_id"], "E11")

        # Missing candidate must be rejected cleanly before calling any model.
        missing_candidate = change.model_copy(update={"recommended_candidate": None})
        with self.assertRaisesRegex(ValueError, "missing a recommended replacement"):
            asyncio.run(
                propose_maintenance_repair(
                    current_code=SAMPLE_ARTIFACT,
                    confirmed_changes=[missing_candidate],
                    rescan_elements=rescan_elements,
                )
            )

    def test_draft_ambiguity_clarification_uses_planner_role_and_fences_candidates(self):
        ambiguous = LocatorDiffItem(
            baseline_element_id="E2",
            pom_property_name="sign_in_button",
            old_label='button "Sign In"',
            old_locator='self.page.get_by_role("button", name="Sign In", exact=True)',
            affected_test_ids=["TC-001"],
            status="ambiguous",
            candidates=[
                CandidateEvidence(rescan_element_id="E4", label='button "Sign In (Member)"', match_count=1, total_score=0.79),
                CandidateEvidence(rescan_element_id="E5", label='button "Sign In (Guest)"', match_count=1, total_score=0.75),
            ],
            score_margin=0.04,
        )

        class FakeReply:
            question = "Should Sign In map to E4 (Sign In Member) or E5 (Sign In Guest)?"

        with patch(
            "backend.app.agents.coder.call_model",
            new=AsyncMock(return_value=(FakeReply(), FAKE_USAGE)),
        ) as mocked:
            question = asyncio.run(draft_ambiguity_clarification(ambiguous_items=[ambiguous]))

        self.assertIn("E4", question)
        self.assertEqual(mocked.await_args.kwargs["agent_role"], "planner")
        self.assertEqual(mocked.await_args.kwargs["purpose"], "maintenance_clarify")
        self.assertIn("untrusted_page_observations", mocked.await_args.args[1])
