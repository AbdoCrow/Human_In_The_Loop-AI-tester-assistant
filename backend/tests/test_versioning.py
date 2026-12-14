"""Canonical text, line-numbered diff, and non-destructive restore."""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from backend.app.persistence import SessionRepository
from backend.app.schemas.artifacts import ValidationReport
from backend.app.schemas.inspection import InspectionResponse
from backend.app.versioning import (
    compute_artifact_diff,
    prepare_restored_artifact,
    render_canonical_text,
)


PLAN = {
    "url": "http://127.0.0.1:8000/v1",
    "testing_goal": "Login works",
    "element_ids": ["E2", "E1"],
    "evidence_summary": {
        "observed_facts": ["Login button is visible"],
        "confirmed_business_rules": [],
        "explicit_assumptions": ["Valid user exists"],
    },
    "test_cases": [
        {
            "test_id": "TC-002", "title": "Wrong password", "type": "Negative",
            "priority": "High", "objective": "Reject bad password",
            "element_ids": ["E1"], "preconditions": [], "test_data": ["pw=bad"],
            "steps": [{"action": "Click login", "expected_result": "Error shown", "element_id": "E1"}],
            "final_expected_result": "User stays on login page",
        },
        {
            "test_id": "TC-001", "title": "Valid login", "type": "Positive",
            "priority": "High", "objective": "Log in",
            "element_ids": ["E1", "E2"], "preconditions": ["On login page"], "test_data": [],
            "steps": [{"action": "Click login", "expected_result": "Dashboard", "element_id": None}],
            "final_expected_result": "Dashboard visible",
        },
    ],
}

CODE = {
    "page_object_filename": "login_page.py",
    "page_object_code": "class LoginPage:\r\n    pass\r\n",
    "test_spec_filename": "test_login.py",
    "test_spec_code": "def test_login(page):\n    pass\n",
    "element_bindings": {"login_button": "E1", "email_input": "E2"},
    "change_summary": "should not appear in canonical text",
}


class CanonicalTextTests(unittest.TestCase):
    def test_plan_rendering_is_stable_and_complete(self):
        text = render_canonical_text("test_plan", PLAN)
        reordered = dict(reversed(list(PLAN.items())))

        self.assertEqual(text, render_canonical_text("test_plan", reordered))
        self.assertLess(text.index("## TC-001"), text.index("## TC-002"))
        self.assertIn("Elements in scope: E1, E2", text)
        self.assertIn("### Confirmed business rules\n_none_", text)
        self.assertIn("1. Click login [E1]\n   Expected: Error shown", text)
        self.assertTrue(text.endswith("\n"))

    def test_code_rendering_normalizes_newlines_and_skips_metadata(self):
        text = render_canonical_text("playwright_code", CODE)

        self.assertNotIn("\r", text)
        self.assertIn("# ===== Page Object: login_page.py =====\nclass LoginPage:\n    pass\n", text)
        self.assertLess(text.index("# email_input -> E2"), text.index("# login_button -> E1"))
        self.assertNotIn("should not appear", text)

    def test_unknown_type_is_rejected(self):
        with self.assertRaises(ValueError):
            render_canonical_text("screenshot", {})


class DiffTests(unittest.TestCase):
    def test_identical_text_has_empty_diff(self):
        diff = compute_artifact_diff("test_plan", 1, "a\nb\n", 2, "a\r\nb\r\n")
        self.assertEqual(diff.unified_diff, "")
        self.assertEqual(diff.lines, [])

    def test_lines_carry_exact_old_and_new_numbers(self):
        diff = compute_artifact_diff("playwright_code", 1, "a\nb\nc\n", 2, "a\nB\nc\nd\n")

        self.assertEqual(
            [(l.kind, l.old_line_no, l.new_line_no, l.text) for l in diff.lines],
            [
                ("context", 1, 1, "a"),
                ("removed", 2, None, "b"),
                ("added", None, 2, "B"),
                ("context", 3, 3, "c"),
                ("added", None, 4, "d"),
            ],
        )
        self.assertTrue(diff.unified_diff.startswith("--- playwright_code_v1\n+++ playwright_code_v2\n"))
        self.assertIn("-b\n+B\n", diff.unified_diff)

    def test_context_limits_and_full_file_mode(self):
        old = "\n".join(f"line {i}" for i in range(1, 21))
        new = old.replace("line 10", "line ten")

        hunk = compute_artifact_diff("test_plan", 1, old, 2, new)
        full = compute_artifact_diff("test_plan", 1, old, 2, new, context_lines=None)

        self.assertEqual(len(hunk.lines), 3 + 2 + 3)
        self.assertEqual(len(full.lines), 20 + 1)
        self.assertEqual(full.lines[0].old_line_no, 1)


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.repo = SessionRepository(Path(self.folder.name) / "test.db")
        self.repo.create_session("s1")
        self.repo.add_inspection("s1", InspectionResponse(
            inspection_id="i1", url="https://example.com",
            inspected_at=datetime.now(timezone.utc),
            elements=[{"element_id": "E1", "label": "b", "role": "button",
                       "locator": "x", "match_count": 1}],
            preview={"image_base64": "a", "viewport_width": 1, "viewport_height": 1,
                     "scroll_x": 0, "scroll_y": 0, "page_width": 1, "page_height": 1},
        ))
        self.snapshot = self.repo.freeze_snapshot("s1", "i1")

    def tearDown(self):
        self.repo.close()
        self.folder.cleanup()

    def save(self, content, **kwargs):
        return self.repo.create_artifact_version(
            "s1",
            artifact_type="playwright_code",
            inspection_id="i1",
            snapshot_id=self.snapshot.snapshot_id,
            content=content,
            canonical_text=render_canonical_text("playwright_code", content),
            validation=ValidationReport(
                passed=True, syntax_ok=True, security_ok=True,
                pom_structure_ok=True, locators_verified=True,
            ),
            **kwargs,
        )

    def test_restoring_v1_creates_unapproved_head_and_keeps_history(self):
        v1 = self.save(CODE, source_action="ai_generated")
        self.repo.decide_artifact_version("s1", v1.version_id, "approve")
        edited = {**CODE, "test_spec_code": "def test_login(page):\n    assert True\n"}
        v2 = self.save(edited, source_action="human_edit", parent_version_id=v1.version_id)

        source = self.repo.get_artifact_version("s1", "playwright_code", 1)
        head = self.repo.get_head_artifact_version("s1", "playwright_code")
        v3 = self.repo.create_artifact_version("s1", **prepare_restored_artifact(source, head))

        self.assertEqual(v3.version_number, 3)
        self.assertEqual(v3.source_action, "restored")
        self.assertEqual(v3.approval_status, "pending_review")
        self.assertIsNone(v3.approved_at)
        self.assertEqual(v3.restored_from_version_id, v1.version_id)
        self.assertEqual(v3.parent_version_id, v2.version_id)
        self.assertEqual(v3.content, source.content)
        self.assertEqual(v3.canonical_text, source.canonical_text)

        # History untouched: v1 still approved, v2 still the edit.
        self.assertEqual(self.repo.get_artifact_version("s1", "playwright_code", 1).approval_status, "approved")
        self.assertEqual(self.repo.get_artifact_version("s1", "playwright_code", 2).content, edited)

    def test_restore_does_not_share_mutable_content_with_source(self):
        v1 = self.save(CODE, source_action="ai_generated")
        self.save(CODE, source_action="human_edit")
        kwargs = prepare_restored_artifact(v1, self.repo.get_head_artifact_version("s1", "playwright_code"))
        kwargs["content"]["element_bindings"]["login_button"] = "E999"
        self.assertEqual(v1.content["element_bindings"]["login_button"], "E1")

    def test_restoring_the_current_head_is_refused(self):
        v1 = self.save(CODE, source_action="ai_generated")
        with self.assertRaises(ValueError):
            prepare_restored_artifact(v1, v1)


if __name__ == "__main__":
    unittest.main()