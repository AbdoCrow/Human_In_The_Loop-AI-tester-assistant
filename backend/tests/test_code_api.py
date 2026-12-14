"""HTTP tests for code generation, revision, manual edit and the Approve-for-Execution gate.

Only the LLM call (`generate_pom_code` / `revise_pom_code`) is faked; the real
LangGraph retry loop, 4-layer validator and Assertion Integrity Auditor run.
"""

import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from backend.app.agents.providers import OllamaError
from backend.app.routes.code import router as code_router
from backend.app.schemas.artifacts import CodeArtifactPayload
from backend.app.schemas.execution import ExecutionCaseResult, ExecutionRunDetail
from backend.app.schemas.model_usage import ModelUsage
from backend.tests.phase2_fixtures import PLAN, Phase2Env


GRAPH = "backend.app.agents.code_graph"

ELEMENTS = [
    {
        "element_id": "E1",
        "label": 'textbox "Email"',
        "role": "textbox",
        "locator": "get_by_test_id('login-email')",
        "locator_strategy": {"kind": "testid", "value": "login-email"},
        "match_count": 1,
    },
    {
        "element_id": "E2",
        "label": 'button "Sign In"',
        "role": "button",
        "locator": "get_by_role('button', name='Sign In')",
        "locator_strategy": {"kind": "role", "role": "button", "name": "Sign In"},
        "match_count": 1,
    },
]

LOGIN_PLAN = {
    **PLAN,
    "element_ids": ["E1", "E2"],
    "test_cases": [{**PLAN["test_cases"][0], "element_ids": ["E1", "E2"],
                    "steps": [{"action": "Type email", "expected_result": "Shown", "element_id": "E1"}]}],
}

POM = (
    "from playwright.sync_api import Page\n\n"
    "class LoginPage:\n"
    "    def __init__(self, page: Page) -> None:\n"
    "        self.page = page\n"
    '        self.email_textbox = self.page.get_by_test_id("login-email")\n'
    '        self.sign_in_button = self.page.get_by_role("button", name="Sign In", exact=True)\n'
)

SPEC = (
    "from playwright.sync_api import Page, expect\n"
    "from pages.login_page import LoginPage\n\n"
    "def test_tc_001_email(page: Page) -> None:\n"
    "    lp = LoginPage(page)\n"
    '    expect(lp.email_textbox).to_have_value("")\n'
)

VALID = CodeArtifactPayload(
    page_object_filename="pages/login_page.py",
    page_object_code=POM,
    test_spec_filename="tests/test_login.py",
    test_spec_code=SPEC,
    element_bindings={"email_textbox": "E1", "sign_in_button": "E2"},
    change_summary="Valid POM",
)

HALLUCINATED = VALID.model_copy(update={
    "page_object_code": POM.replace('get_by_test_id("login-email")', 'locator("#hallucinated")'),
})

STRONGER_SPEC = SPEC + "    expect(lp.sign_in_button).to_be_enabled()\n"
WEAKENED_SPEC = SPEC.replace('expect(lp.email_textbox).to_have_value("")', "expect(lp.email_textbox).to_be_attached()")


def usage() -> ModelUsage:
    return ModelUsage(model="qwen2.5-coder", provider="Ollama", total_tokens=120, response_time_ms=900)


def coder_returning(*artifacts: CodeArtifactPayload):
    """Fake LLM step: records usage like the real adapter, returns artifacts in order."""
    calls: list[dict] = []

    async def fake(**kwargs):
        calls.append(kwargs)
        kwargs["save_usage"](usage())
        return artifacts[min(len(calls), len(artifacts)) - 1]

    fake.calls = calls
    return fake


class CodeApiTests(unittest.TestCase):
    def setUp(self):
        self.env = Phase2Env(code_router)
        self.env.seed_session("s1", elements=ELEMENTS)
        self.env.seed_session("s2", elements=ELEMENTS)
        self.client = self.env.client
        self.plan = self.env.save_version(
            artifact_type="test_plan", content=LOGIN_PLAN, approval_status="approved",
        )

    def tearDown(self):
        self.env.close()

    def generate(self, fake, plan_version_id=None, session_id="s1"):
        with patch(f"{GRAPH}.generate_pom_code", side_effect=fake):
            return self.client.post(
                f"/sessions/{session_id}/code/generate",
                json={"plan_version_id": plan_version_id or self.plan.version_id},
            )

    def approve(self, number, decision="approve", session_id="s1"):
        return self.client.post(
            f"/sessions/{session_id}/code/versions/{number}/approve", json={"decision": decision},
        )

    def generated_and_approved(self):
        self.assertEqual(self.generate(coder_returning(VALID)).status_code, 200)
        self.assertEqual(self.approve(1).status_code, 200)
        return self.env.repo.get_artifact_version("s1", "playwright_code", 1)

    # -- generate -----------------------------------------------------------

    def test_generate_saves_pending_version_with_plan_link_and_coder_telemetry(self):
        fake = coder_returning(VALID)
        response = self.generate(fake)
        self.assertEqual(response.status_code, 200, response.text)

        version = response.json()
        self.assertEqual(version["version_number"], 1)
        self.assertEqual(version["source_action"], "ai_generated")
        self.assertEqual(version["approval_status"], "pending_review")
        self.assertTrue(version["validation"]["passed"])
        self.assertEqual(version["snapshot_id"], self.plan.snapshot_id)
        self.assertEqual(version["content"]["plan_version_id"], self.plan.version_id)
        self.assertNotIn("plan_version_id", version["canonical_text"])

        # Coder got the frozen plan, not live state.
        self.assertEqual(fake.calls[0]["approved_cases"][0]["test_id"], "TC-001")

        calls = self.env.repo.list_model_calls("s1")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].agent_role, "coder")
        self.assertEqual(calls[0].purpose, "coder_generate")
        self.assertEqual(calls[0].artifact_version_id, version["version_id"])

    def test_generate_requires_an_approved_plan_of_this_session(self):
        pending_plan = self.env.save_version(artifact_type="test_plan", content=LOGIN_PLAN)
        foreign_plan = self.env.save_version(
            session_id="s2", artifact_type="test_plan", content=LOGIN_PLAN, approval_status="approved",
        )
        fake = coder_returning(VALID)

        self.assertEqual(self.generate(fake, pending_plan.version_id).status_code, 409)
        self.assertEqual(self.generate(fake, foreign_plan.version_id).status_code, 404)
        self.assertEqual(self.generate(fake, "does-not-exist").status_code, 404)
        self.assertEqual(fake.calls, [], "The Coder must not run when the gate refuses.")

    def test_code_version_id_cannot_be_used_as_a_plan(self):
        code = self.generate(coder_returning(VALID)).json()
        self.assertEqual(self.generate(coder_returning(VALID), code["version_id"]).status_code, 404)

    def test_code_failing_validation_after_retries_is_saved_but_cannot_be_approved(self):
        fake = coder_returning(HALLUCINATED)
        version = self.generate(fake).json()

        self.assertEqual(len(fake.calls), 3, "1 attempt + 2 capped retries")
        self.assertFalse(version["validation"]["passed"])
        self.assertFalse(version["validation"]["locators_verified"])
        self.assertEqual(version["approval_status"], "pending_review")
        self.assertEqual(self.approve(1).status_code, 409)

        linked = [c for c in self.env.repo.list_model_calls("s1") if c.artifact_version_id == version["version_id"]]
        self.assertEqual(len(linked), 3)

    def test_model_unavailable_returns_503_and_saves_nothing(self):
        async def down(**kwargs):
            raise OllamaError("Ollama is not running.")

        self.assertEqual(self.generate(down).status_code, 503)
        self.assertEqual(self.env.repo.list_artifact_versions("s1", "playwright_code"), [])

    # -- approve ------------------------------------------------------------

    def test_valid_code_is_approved_once_and_binds_to_that_version(self):
        self.generate(coder_returning(VALID))
        approved = self.approve(1)
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["approval_status"], "approved")
        self.assertIsNotNone(approved.json()["approved_at"])
        self.assertEqual(self.approve(1).status_code, 409)
        self.assertEqual(self.approve(1, "reject").status_code, 409)
        self.assertEqual(self.approve(7).status_code, 404)
        self.assertEqual(self.approve(1, session_id="s2").status_code, 404)

    # -- revise -------------------------------------------------------------

    def revise(self, fake, **body):
        with patch(f"{GRAPH}.revise_pom_code", side_effect=fake):
            return self.client.post("/sessions/s1/code/revise", json=body)

    def test_revision_creates_new_pending_version_and_keeps_approved_one(self):
        v1 = self.generated_and_approved()
        stronger = VALID.model_copy(update={"test_spec_code": STRONGER_SPEC})
        response = self.revise(
            coder_returning(stronger), code_version_id=v1.version_id, feedback="Also check the button.",
        )
        self.assertEqual(response.status_code, 200, response.text)

        v2 = response.json()
        self.assertEqual(v2["version_number"], 2)
        self.assertEqual(v2["source_action"], "feedback_revision")
        self.assertEqual(v2["approval_status"], "pending_review")
        self.assertEqual(v2["parent_version_id"], v1.version_id)
        self.assertEqual(v2["content"]["plan_version_id"], self.plan.version_id)
        self.assertEqual(
            self.env.repo.get_artifact_version("s1", "playwright_code", 1).approval_status, "approved",
        )

    def test_revision_receives_failure_evidence_of_its_own_run_only(self):
        v1 = self.generated_and_approved()
        now = datetime.now(timezone.utc)
        self.env.repo.save_execution_run("s1", ExecutionRunDetail(
            run_id="r1", session_id="s1", code_version_id=v1.version_id,
            target_url="http://127.0.0.1:8000/v1", status="failed", started_at=now,
            execution_duration_ms=1500, passed_count=0, failed_count=1, total_count=1,
            stderr="boom",
            cases=[ExecutionCaseResult(
                test_id="TC-001", title="email", status="failed", duration_ms=1500,
                error_message="Timeout", traceback="Traceback...", screenshot_base64="HUGE",
            )],
        ))
        fake = coder_returning(VALID.model_copy(update={"test_spec_code": STRONGER_SPEC}))

        ok = self.revise(fake, code_version_id=v1.version_id, feedback="Fix it", execution_run_id="r1")
        self.assertEqual(ok.status_code, 200, ok.text)
        context = fake.calls[0]["failure_context"]
        self.assertEqual(context["failed_cases"][0]["error_message"], "Timeout")
        self.assertNotIn("screenshot_base64", context["failed_cases"][0])

        v2 = ok.json()
        wrong = self.revise(fake, code_version_id=v2["version_id"], feedback="x", execution_run_id="r1")
        self.assertEqual(wrong.status_code, 409)
        missing = self.revise(fake, code_version_id=v1.version_id, feedback="x", execution_run_id="nope")
        self.assertEqual(missing.status_code, 404)

    def test_ai_revision_that_weakens_assertions_cannot_be_approved(self):
        v1 = self.generated_and_approved()
        weakened = VALID.model_copy(update={"test_spec_code": WEAKENED_SPEC})
        v2 = self.revise(coder_returning(weakened), code_version_id=v1.version_id, feedback="make it pass").json()

        self.assertFalse(v2["validation"]["assertions_intact"])
        self.assertFalse(v2["validation"]["passed"])
        self.assertEqual(self.approve(2).status_code, 409)

    # -- manual edit --------------------------------------------------------

    def edit(self, number, **overrides):
        body = {"page_object_code": POM, "test_spec_code": SPEC, **overrides}
        return self.client.post(f"/sessions/s1/code/versions/{number}/edit", json=body)

    def test_valid_manual_edit_is_new_pending_version_that_can_be_approved(self):
        v1 = self.generated_and_approved()
        response = self.edit(1, test_spec_code=STRONGER_SPEC)
        self.assertEqual(response.status_code, 200, response.text)

        v2 = response.json()
        self.assertEqual(v2["source_action"], "human_edit")
        self.assertEqual(v2["approval_status"], "pending_review")
        self.assertEqual(v2["parent_version_id"], v1.version_id)
        self.assertEqual(v2["content"]["element_bindings"], VALID.element_bindings)
        self.assertTrue(v2["validation"]["passed"], v2["validation"])
        self.assertEqual(self.approve(2).status_code, 200)

    def test_manual_edit_is_validated_and_unsafe_code_cannot_be_approved(self):
        self.generated_and_approved()
        bad = self.edit(1, test_spec_code=SPEC + "import os\nos.system('rm -rf /')\n").json()
        self.assertFalse(bad["validation"]["passed"])
        self.assertFalse(bad["validation"]["security_ok"])
        self.assertEqual(self.approve(2).status_code, 409)

        broken = self.edit(1, page_object_code="class LoginPage(:\n").json()
        self.assertFalse(broken["validation"]["syntax_ok"])

    def test_manual_assertion_weakening_is_a_visible_warning(self):
        self.generated_and_approved()
        edited = self.edit(1, test_spec_code=WEAKENED_SPEC).json()
        self.assertTrue(
            any(w.startswith("Assertion Integrity:") for w in edited["validation"]["warnings"]),
            edited["validation"],
        )

    def test_no_op_edit_and_missing_version_are_refused(self):
        self.generated_and_approved()
        self.assertEqual(self.edit(1).status_code, 409)
        self.assertEqual(self.edit(9, test_spec_code=STRONGER_SPEC).status_code, 404)


if __name__ == "__main__":
    unittest.main()
