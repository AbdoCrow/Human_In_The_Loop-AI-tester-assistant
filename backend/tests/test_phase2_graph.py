import asyncio
import unittest
from unittest.mock import patch

from backend.app.agents.code_graph import MAX_CODER_RETRIES, run_code_workflow
from backend.app.agents.tools import (
    MAX_TOOL_HOPS,
    ScopedToolDispatcher,
    ToolAccessError,
    ToolContext,
    ToolLimitError,
)
from backend.app.schemas.artifacts import CodeArtifactPayload
from backend.app.schemas.maintenance import CandidateEvidence, LocatorDiffItem
from backend.app.schemas.model_usage import ModelUsage
from backend.app.workflow import code_generation_graph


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

VALID_ARTIFACT = CodeArtifactPayload(
    page_object_filename="pages/login_page.py",
    page_object_code=(
        "from playwright.sync_api import Page\n\n"
        "class LoginPage:\n"
        "    def __init__(self, page: Page) -> None:\n"
        "        self.page = page\n"
        '        self.email_textbox = self.page.get_by_test_id("login-email")\n'
        '        self.sign_in_button = self.page.get_by_role("button", name="Sign In", exact=True)\n'
    ),
    test_spec_filename="tests/test_login.py",
    test_spec_code=(
        "from playwright.sync_api import Page, expect\n"
        "from pages.login_page import LoginPage\n\n"
        "def test_tc_001_email(page: Page) -> None:\n"
        "    lp = LoginPage(page)\n"
        '    expect(lp.email_textbox).to_have_value("")\n'
    ),
    element_bindings={"email_textbox": "E1", "sign_in_button": "E2"},
    change_summary="Valid POM",
)

BAD_LOCATOR_ARTIFACT = VALID_ARTIFACT.model_copy(
    update={
        "page_object_code": VALID_ARTIFACT.page_object_code.replace(
            'get_by_test_id("login-email")',
            'locator("#hallucinated")',
        )
    }
)


def _fake_usage(attempt: int) -> ModelUsage:
    return ModelUsage(model="qwen3:8b", provider="Ollama", total_tokens=100 * attempt, response_time_ms=50.0)


class CodeGraphStage7Tests(unittest.TestCase):
    def test_valid_first_attempt_completes_without_retries(self):
        saved_usages: list[ModelUsage] = []

        async def fake_generate(**kwargs):
            kwargs["save_usage"](_fake_usage(1))
            return VALID_ARTIFACT

        with patch("backend.app.agents.code_graph.generate_pom_code", side_effect=fake_generate):
            result = asyncio.run(
                run_code_workflow(
                    mode="generate",
                    target_url="http://127.0.0.1:8080/v1/",
                    frozen_elements=FROZEN_ELEMENTS,
                    expected_test_ids=["TC-001"],
                    approved_cases=[{"test_id": "TC-001", "element_ids": ["E1", "E2"]}],
                    save_usage=saved_usages.append,
                )
            )

        self.assertIsNotNone(code_generation_graph)
        self.assertTrue(result.validation.passed)
        self.assertEqual(result.attempts, 1)
        self.assertEqual(len(result.usages), 1)
        self.assertEqual(len(saved_usages), 1)
        self.assertEqual(
            [entry.tool_name for entry in result.tool_audit_log],
            ["get_selected_elements", "get_verified_locator_map"],
        )

    def test_self_corrects_on_retry_and_passes_prior_errors(self):
        seen_errors: list[list[str] | None] = []
        saved_usages: list[ModelUsage] = []

        async def fake_generate(**kwargs):
            seen_errors.append(kwargs.get("validation_errors"))
            attempt = len(seen_errors)
            kwargs["save_usage"](_fake_usage(attempt))
            return BAD_LOCATOR_ARTIFACT if attempt == 1 else VALID_ARTIFACT

        with patch("backend.app.agents.code_graph.generate_pom_code", side_effect=fake_generate):
            result = asyncio.run(
                run_code_workflow(
                    mode="generate",
                    target_url="http://127.0.0.1:8080/v1/",
                    frozen_elements=FROZEN_ELEMENTS,
                    expected_test_ids=["TC-001"],
                    approved_cases=[{"test_id": "TC-001", "element_ids": ["E1", "E2"]}],
                    save_usage=saved_usages.append,
                )
            )

        self.assertTrue(result.validation.passed)
        self.assertEqual(result.attempts, 2)
        self.assertIsNone(seen_errors[0])
        self.assertTrue(any("Locator mismatch" in err for err in (seen_errors[1] or [])))
        self.assertEqual(len(saved_usages), 2)

    def test_stops_after_max_retries_on_persistent_failure(self):
        calls = 0

        async def always_bad(**kwargs):
            nonlocal calls
            calls += 1
            kwargs["save_usage"](_fake_usage(calls))
            return BAD_LOCATOR_ARTIFACT

        with patch("backend.app.agents.code_graph.generate_pom_code", side_effect=always_bad):
            result = asyncio.run(
                run_code_workflow(
                    mode="generate",
                    target_url="http://127.0.0.1:8080/v1/",
                    frozen_elements=FROZEN_ELEMENTS,
                    expected_test_ids=["TC-001"],
                    max_retries=100,
                )
            )

        self.assertFalse(result.validation.passed)
        self.assertEqual(result.attempts, MAX_CODER_RETRIES + 1)
        self.assertEqual(len(result.usages), MAX_CODER_RETRIES + 1)

    def test_repair_mode_enforces_strict_assertions_and_retries_weakened_patch(self):
        rescan_elements = [
            {
                "element_id": "E10",
                "label": 'textbox "Email"',
                "role": "textbox",
                "locator_strategy": {"kind": "testid", "value": "account-email-field"},
                "match_count": 1,
            },
            FROZEN_ELEMENTS[1],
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
                match_count=1,
                total_score=0.92,
            ),
        )
        repaired_pom = VALID_ARTIFACT.page_object_code.replace("login-email", "account-email-field")
        weakened_repair = VALID_ARTIFACT.model_copy(
            update={
                "page_object_code": repaired_pom,
                "test_spec_code": VALID_ARTIFACT.test_spec_code.replace('to_have_value("")', "to_be_visible()"),
                "element_bindings": {"email_textbox": "E10", "sign_in_button": "E2"},
            }
        )
        clean_repair = weakened_repair.model_copy(update={"test_spec_code": VALID_ARTIFACT.test_spec_code})

        attempts = 0

        async def fake_repair(**kwargs):
            nonlocal attempts
            attempts += 1
            kwargs["save_usage"](_fake_usage(attempts))
            return weakened_repair if attempts == 1 else clean_repair

        with patch("backend.app.agents.code_graph.propose_maintenance_repair", side_effect=fake_repair):
            result = asyncio.run(
                run_code_workflow(
                    mode="repair",
                    target_url="http://127.0.0.1:8080/v2/",
                    frozen_elements=rescan_elements,
                    expected_test_ids=["TC-001"],
                    current_code=VALID_ARTIFACT,
                    confirmed_changes=[change],
                )
            )

        self.assertTrue(result.validation.passed)
        self.assertTrue(result.validation.assertions_intact)
        self.assertEqual(result.attempts, 2)

    def test_revise_mode_retries_and_self_corrects_structural_assertion_weakening(self):
        weakened_rev = VALID_ARTIFACT.model_copy(
            update={
                "test_spec_code": VALID_ARTIFACT.test_spec_code.replace('to_have_value("")', "to_be_visible()"),
            }
        )
        attempts = 0

        async def fake_revise(**kwargs):
            nonlocal attempts
            attempts += 1
            kwargs["save_usage"](_fake_usage(attempts))
            return weakened_rev if attempts == 1 else VALID_ARTIFACT

        with patch("backend.app.agents.code_graph.revise_pom_code", side_effect=fake_revise):
            result = asyncio.run(
                run_code_workflow(
                    mode="revise",
                    target_url="http://127.0.0.1:8080/v1/",
                    frozen_elements=FROZEN_ELEMENTS,
                    expected_test_ids=["TC-001"],
                    current_code=VALID_ARTIFACT,
                    feedback="Make the test pass",
                )
            )

        self.assertTrue(result.validation.passed)
        self.assertTrue(result.validation.assertions_intact)
        self.assertEqual(result.attempts, 2)

    def test_tool_context_selected_element_ids_constrains_coder_and_validator_scope(self):
        seen_element_ids: list[list[str]] = []
        e1_only_artifact = CodeArtifactPayload(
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
                '    expect(lp.email_textbox).to_have_value("")\n'
            ),
            element_bindings={"email_textbox": "E1"},
        )

        async def fake_generate(**kwargs):
            seen_element_ids.append([str(e["element_id"]) for e in kwargs["frozen_elements"]])
            kwargs["save_usage"](_fake_usage(1))
            return e1_only_artifact

        scoped_ctx = ToolContext(
            session_id="sess-1",
            inspection_id="insp-1",
            url="http://127.0.0.1:8080/v1/",
            captured_at="2026-12-13T00:00:00Z",
            frozen_elements=tuple(FROZEN_ELEMENTS),
            selected_element_ids=("E1",),
        )
        with patch("backend.app.agents.code_graph.generate_pom_code", side_effect=fake_generate):
            result = asyncio.run(
                run_code_workflow(
                    mode="generate",
                    target_url="http://127.0.0.1:8080/v1/",
                    frozen_elements=FROZEN_ELEMENTS,
                    expected_test_ids=["TC-001"],
                    approved_cases=[{"test_id": "TC-001", "element_ids": ["E1"]}],
                    tool_context=scoped_ctx,
                )
            )
        self.assertTrue(result.validation.passed)
        self.assertEqual(seen_element_ids, [["E1"]])

        # Referencing unselected E2 must fail Layer 4 validation under the scoped ToolContext.
        async def fake_out_of_scope(**kwargs):
            kwargs["save_usage"](_fake_usage(1))
            return VALID_ARTIFACT

        with patch("backend.app.agents.code_graph.generate_pom_code", side_effect=fake_out_of_scope):
            blocked = asyncio.run(
                run_code_workflow(
                    mode="generate",
                    target_url="http://127.0.0.1:8080/v1/",
                    frozen_elements=FROZEN_ELEMENTS,
                    expected_test_ids=["TC-001"],
                    approved_cases=[{"test_id": "TC-001", "element_ids": ["E1"]}],
                    tool_context=scoped_ctx,
                    max_retries=0,
                )
            )
        self.assertFalse(blocked.validation.passed)
        self.assertFalse(blocked.validation.locators_verified)


class ScopedToolsStage7Tests(unittest.TestCase):
    def _context(self) -> ToolContext:
        return ToolContext(
            session_id="sess-1",
            inspection_id="insp-1",
            url="http://127.0.0.1:8080/v1/",
            captured_at="2026-12-13T00:00:00Z",
            frozen_elements=tuple(FROZEN_ELEMENTS),
            selected_element_ids=("E1",),
            has_newer_inspection=True,
            latest_execution_result={"run_id": "run-1", "status": "failed"},
        )

    def test_planner_and_coder_role_allowlists_and_scope_isolation(self):
        planner = ScopedToolDispatcher(context=self._context(), agent_role="planner")
        selected = planner.call("get_selected_elements")
        self.assertEqual([e["element_id"] for e in selected["elements"]], ["E1"])
        summary = planner.call("get_inspection_summary")
        self.assertTrue(summary["has_newer_inspection"])
        self.assertEqual(summary["observed_count"], 2)

        with self.assertRaises(ToolAccessError):
            planner.call("get_latest_execution_result")

        coder = ScopedToolDispatcher(context=self._context(), agent_role="coder")
        locators = coder.call("get_verified_locator_map")
        self.assertEqual(list(locators["verified_locator_registry"].keys()), ["E1"])
        latest = coder.call("get_latest_execution_result")
        self.assertEqual(latest["execution"]["run_id"], "run-1")

    def test_rejects_model_supplied_args_and_enforces_max_tool_hops(self):
        coder = ScopedToolDispatcher(context=self._context(), agent_role="coder")
        with self.assertRaises(ToolAccessError):
            coder.call("get_selected_elements", arguments={"session_id": "other-session"})

        for _ in range(MAX_TOOL_HOPS):
            coder.call("get_selected_elements")
        with self.assertRaises(ToolLimitError):
            coder.call("get_selected_elements")
        self.assertEqual(coder.hops_used, MAX_TOOL_HOPS)
        self.assertEqual(coder.audit_log[-1].status, "limit_exceeded")

    def test_propose_maintenance_repair_matches_unchanged_by_locator_when_ids_shift(self):
        """When an inserted v2 control reuses an old element_id, unchanged bindings keep their locator."""
        from backend.app.agents.coder import propose_maintenance_repair
        from backend.app.schemas.artifacts import CodeArtifactPayload
        from backend.app.schemas.maintenance import CandidateEvidence, LocatorDiffItem

        current = CodeArtifactPayload(
            page_object_filename="pages/login_page.py",
            page_object_code=(
                "from playwright.sync_api import Page\n\n"
                "class LoginPage:\n"
                "    def __init__(self, page: Page) -> None:\n"
                "        self.page = page\n"
                '        self.email = self.page.locator("#email-input")\n'
                '        self.status = self.page.locator("#status-message")\n'
            ),
            test_spec_filename="tests/test_login.py",
            test_spec_code="def test_tc_001(page): pass\n",
            element_bindings={"email": "E1", "status": "E2"},
        )
        rescan_elements = [
            {"element_id": "E1", "label": 'textbox "Email"', "role": "textbox", "locator_strategy": {"kind": "css", "selector": "#account-email"}, "match_count": 1},
            {"element_id": "E2", "label": 'button "Guest"', "role": "button", "locator_strategy": {"kind": "css", "selector": "#guest-btn"}, "match_count": 1},
            {"element_id": "E3", "label": "status", "role": "status", "locator_strategy": {"kind": "css", "selector": "#status-message"}, "match_count": 1},
        ]
        confirmed = [
            LocatorDiffItem(
                baseline_element_id="E1",
                pom_property_name="email",
                old_label='textbox "Email"',
                old_locator='self.page.locator("#email-input")',
                affected_test_ids=["TC-001"],
                status="locator_changed_clear",
                recommended_candidate=CandidateEvidence(
                    rescan_element_id="E1",
                    label='textbox "Email"',
                    role="textbox",
                    locator_strategy={"kind": "css", "selector": "#account-email"},
                    python_locator='self.page.locator("#account-email")',
                    match_count=1,
                    total_score=0.95,
                ),
            )
        ]
        captured: dict[str, object] = {}

        async def fake_call_coder(**kwargs):
            captured["payload"] = kwargs["prompt_payload"]
            return current

        with patch("backend.app.agents.coder._call_coder", side_effect=fake_call_coder):
            asyncio.run(propose_maintenance_repair(
                current_code=current,
                confirmed_changes=confirmed,
                rescan_elements=rescan_elements,
                target_url="http://127.0.0.1:8765/v2/index.html",
            ))

        unchanged = captured["payload"]["unchanged_bindings"]
        self.assertEqual(len(unchanged), 1)
        self.assertEqual(unchanged[0]["pom_property_name"], "status")
        self.assertEqual(unchanged[0]["rescan_element_id"], "E3")
        self.assertIn("#status-message", unchanged[0]["python_locator"])
