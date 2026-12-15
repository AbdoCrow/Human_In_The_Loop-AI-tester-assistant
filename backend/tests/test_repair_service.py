import asyncio
import unittest
from unittest.mock import patch

import backend.app.maintenance.repair_service as repair_service
from backend.app.agents.code_graph import CodeWorkflowResult
from backend.app.schemas.artifacts import CodeArtifactPayload, ValidationReport
from backend.app.schemas.maintenance import AmbiguitySelection


def element(element_id, role, tag, attributes, accessible_name, ancestor_path, strategy, match_count=1):
    return {
        "element_id": element_id,
        "label": f'{role} "{accessible_name}"',
        "role": role,
        "match_count": match_count,
        "locator_strategy": strategy,
        "fingerprint": {
            "tag": tag,
            "text": accessible_name,
            "accessible_name": accessible_name,
            "attributes": attributes,
            "classes": [],
            "ancestor_path": ancestor_path,
            "sibling_index": 0,
        },
        "bounding_box": None,
    }


FORM = ["form#login-form", "section#auth"]
ACTIONS = ["div.actions", "form#login-form", "section#auth"]

EMAIL_V1 = element("E1", "textbox", "input",
    {"data-testid": "login-email", "id": "email-input", "name": "email", "type": "email", "placeholder": "you@example.com"},
    "Email", FORM, {"kind": "testid", "value": "login-email"})
EMAIL_V2 = element("R1", "textbox", "input",
    {"data-testid": "account-email-field", "id": "account-email", "name": "email", "type": "email", "placeholder": "you@example.com"},
    "Email", FORM, {"kind": "testid", "value": "account-email-field"})
PASSWORD = element("E2", "textbox", "input",
    {"data-testid": "login-password", "id": "password-input", "name": "password", "type": "password"},
    "Password", FORM, {"kind": "testid", "value": "login-password"})
SUBMIT_V1 = element("E3", "button", "button",
    {"data-testid": "login-submit", "id": "submit-btn", "type": "submit"},
    "Sign In", ACTIONS, {"kind": "role", "role": "button", "name": "Sign In"})
MEMBER_BTN = element("R3", "button", "button",
    {"data-testid": "member-signin", "id": "member-signin-btn", "type": "submit"},
    "Sign In (Member)", ACTIONS, {"kind": "role", "role": "button", "name": "Sign In (Member)"})
GUEST_BTN = element("R4", "button", "button",
    {"data-testid": "guest-signin", "id": "guest-signin-btn", "type": "button"},
    "Sign In (Guest)", ACTIONS, {"kind": "role", "role": "button", "name": "Sign In (Guest)"})


CURRENT_CODE = CodeArtifactPayload(
    page_object_filename="pages/login_page.py",
    page_object_code=(
        "from playwright.sync_api import Page\n\n"
        "class LoginPage:\n"
        "    def __init__(self, page: Page) -> None:\n"
        "        self.page = page\n"
        '        self.email = self.page.get_by_test_id("login-email")\n'
    ),
    test_spec_filename="tests/test_login.py",
    test_spec_code=(
        "from playwright.sync_api import Page, expect\n"
        "from pages.login_page import LoginPage\n\n"
        "def test_tc_001_email(page: Page) -> None:\n"
        "    lp = LoginPage(page)\n"
        '    expect(lp.email).to_have_value("")\n'
    ),
    element_bindings={"email": "E1", "password": "E2", "submit": "E3"},
)


def _repaired_result() -> CodeWorkflowResult:
    repaired = CURRENT_CODE.model_copy(update={
        "page_object_code": CURRENT_CODE.page_object_code.replace("login-email", "account-email-field"),
        "element_bindings": {"email": "R1", "password": "E2", "submit": "E3"},
    })
    validation = ValidationReport(
        passed=True, syntax_ok=True, security_ok=True, pom_structure_ok=True, locators_verified=True,
    )
    return CodeWorkflowResult(artifact=repaired, validation=validation, attempts=1, usages=[])


async def _fake_clarify(**_kwargs) -> str:
    return "Two sign-in buttons now exist. Which one replaces the original Sign In button?"


async def _fake_workflow(**_kwargs) -> CodeWorkflowResult:
    return _repaired_result()


def _analyze(baseline, rescan, current_code, affected):
    return asyncio.run(repair_service.analyze_rescan_for_maintenance(
        session_id="s1",
        baseline_snapshot_id="snap-1",
        baseline_elements=baseline,
        rescan_inspection_id="insp-2",
        rescan_elements=rescan,
        code_version_id="cv-1",
        current_code=current_code,
        affected_tests_by_element=affected,
    ))


class AnalyzeRescanTests(unittest.TestCase):
    def test_clean_when_nothing_changed(self):
        report = _analyze(
            [EMAIL_V1, PASSWORD], [EMAIL_V1, PASSWORD],
            CURRENT_CODE.model_copy(update={"element_bindings": {"email": "E1", "password": "E2"}}),
            {"E1": ["TC-001"]},
        )
        self.assertEqual(report.status, "clean")
        self.assertIsNone(report.proposed_code)

    def test_clarification_required_on_ambiguous_change(self):
        with patch.object(repair_service, "draft_ambiguity_clarification", side_effect=_fake_clarify), \
                patch.object(repair_service, "run_code_workflow", side_effect=_fake_workflow):
            report = _analyze(
                [EMAIL_V1, PASSWORD, SUBMIT_V1], [EMAIL_V2, PASSWORD, MEMBER_BTN, GUEST_BTN],
                CURRENT_CODE, {"E1": ["TC-001"], "E3": ["TC-001"]},
            )
        self.assertEqual(report.status, "clarification_required")
        self.assertTrue(report.clarification_question)
        self.assertIsNone(report.proposed_code)

    def test_proposal_ready_when_all_changes_clear(self):
        with patch.object(repair_service, "run_code_workflow", side_effect=_fake_workflow), \
                patch.object(repair_service, "draft_ambiguity_clarification", side_effect=_fake_clarify):
            report = _analyze(
                [EMAIL_V1, PASSWORD], [EMAIL_V2, PASSWORD],
                CURRENT_CODE.model_copy(update={"element_bindings": {"email": "E1", "password": "E2"}}),
                {"E1": ["TC-001"]},
            )
        self.assertEqual(report.status, "proposal_ready")
        self.assertEqual(report.proposed_code.element_bindings["email"], "R1")
        self.assertIn("account-email-field", report.proposed_unified_diff)
        self.assertTrue(report.proposed_validation.passed)


class ResolveClarificationTests(unittest.TestCase):
    def _ambiguous_report(self):
        return _analyze(
            [EMAIL_V1, PASSWORD, SUBMIT_V1], [EMAIL_V2, PASSWORD, MEMBER_BTN, GUEST_BTN],
            CURRENT_CODE, {"E1": ["TC-001"], "E3": ["TC-001"]},
        )

    def test_selected_candidate_produces_proposal(self):
        with patch.object(repair_service, "draft_ambiguity_clarification", side_effect=_fake_clarify), \
                patch.object(repair_service, "run_code_workflow", side_effect=_fake_workflow):
            report = self._ambiguous_report()
            self.assertEqual(report.status, "clarification_required")
            resolved = asyncio.run(repair_service.resolve_maintenance_clarification(
                existing_report=report,
                selections=[AmbiguitySelection(baseline_element_id="E3", selected_rescan_element_id="R3")],
                current_code=CURRENT_CODE,
                rescan_elements=[EMAIL_V2, PASSWORD, MEMBER_BTN, GUEST_BTN],
            ))
        self.assertEqual(resolved.status, "proposal_ready")
        submit_item = next(item for item in resolved.diff_items if item.pom_property_name == "submit")
        self.assertEqual(submit_item.status, "locator_changed_clear")
        self.assertEqual(submit_item.recommended_candidate.rescan_element_id, "R3")

    def test_unresolved_selection_reasks(self):
        with patch.object(repair_service, "draft_ambiguity_clarification", side_effect=_fake_clarify), \
                patch.object(repair_service, "run_code_workflow", side_effect=_fake_workflow):
            report = self._ambiguous_report()
            resolved = asyncio.run(repair_service.resolve_maintenance_clarification(
                existing_report=report,
                selections=[AmbiguitySelection(baseline_element_id="E3", selected_rescan_element_id=None)],
                current_code=CURRENT_CODE,
                rescan_elements=[EMAIL_V2, PASSWORD, MEMBER_BTN, GUEST_BTN],
            ))
        self.assertEqual(resolved.status, "clarification_required")

    def test_forwards_rescan_url_and_usage_callbacks(self):
        captured: dict[str, object] = {}

        async def capture_workflow(**kwargs):
            captured["workflow"] = kwargs
            return _repaired_result()

        def usage_cb(_u):
            pass

        with patch.object(repair_service, "run_code_workflow", side_effect=capture_workflow):
            report = asyncio.run(repair_service.analyze_rescan_for_maintenance(
                session_id="s1",
                baseline_snapshot_id="snap-1",
                baseline_elements=[EMAIL_V1, PASSWORD],
                rescan_inspection_id="insp-2",
                rescan_elements=[EMAIL_V2, PASSWORD],
                code_version_id="cv-1",
                current_code=CURRENT_CODE.model_copy(update={"element_bindings": {"email": "E1", "password": "E2"}}),
                affected_tests_by_element={"E1": ["TC-001"]},
                rescan_url="http://127.0.0.1:8765/v2/index.html",
                save_repair_usage=usage_cb,
            ))
        self.assertEqual(report.status, "proposal_ready")
        self.assertEqual(captured["workflow"]["target_url"], "http://127.0.0.1:8765/v2/index.html")
        self.assertIs(captured["workflow"]["save_usage"], usage_cb)


if __name__ == "__main__":
    unittest.main()
