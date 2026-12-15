"""Phase 2 repository: frozen snapshots and immutable artifact versions."""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from backend.app.persistence import (
    ApprovalGateError,
    ArtifactVersionNotFoundError,
    InspectionNotFoundError,
    SessionRepository,
    SnapshotNotFoundError,
)
from backend.app.schemas.artifacts import ValidationReport
from backend.app.schemas.inspection import InspectionResponse


def make_inspection(inspection_id="i1", scroll_y=0.0):
    return InspectionResponse(
        inspection_id=inspection_id,
        url="https://example.com",
        inspected_at=datetime.now(timezone.utc),
        elements=[
            {
                "element_id": "E1",
                "label": "button Login",
                "role": "button",
                "locator": "get_by_role('button', name='Login')",
                "match_count": 1,
            }
        ],
        preview={
            "image_base64": "abc",
            "viewport_width": 10,
            "viewport_height": 10,
            "scroll_x": 0,
            "scroll_y": scroll_y,
            "page_width": 10,
            "page_height": 100,
        },
    )


def report(passed: bool) -> ValidationReport:
    return ValidationReport(
        passed=passed,
        syntax_ok=True,
        security_ok=passed,
        pom_structure_ok=True,
        locators_verified=True,
        errors=[] if passed else ["Layer 2: forbidden import 'os'."],
    )


CODE = {
    "page_object_filename": "login_page.py",
    "page_object_code": "class LoginPage: ...\n",
    "test_spec_filename": "test_login.py",
    "test_spec_code": "def test_login(page): ...\n",
    "element_bindings": {"login_button": "E1"},
}


class VersionRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.repo = SessionRepository(Path(self.folder.name) / "test.db")
        for session_id in ("s1", "s2"):
            self.repo.create_session(session_id)
        self.repo.add_inspection("s1", make_inspection("i1"))
        self.repo.add_inspection("s2", make_inspection("i2"))

    def tearDown(self):
        self.repo.close()
        self.folder.cleanup()

    def new_code_version(self, session_id="s1", validation=None, **kwargs):
        return self.repo.create_artifact_version(
            session_id,
            artifact_type="playwright_code",
            inspection_id="i1" if session_id == "s1" else "i2",
            source_action=kwargs.pop("source_action", "ai_generated"),
            content=CODE,
            canonical_text="code text",
            validation=validation if validation is not None else report(True),
            **kwargs,
        )

    # -- snapshots ----------------------------------------------------------

    def test_snapshot_survives_later_preview_scrolling(self):
        snapshot = self.repo.freeze_snapshot("s1", "i1")
        self.repo.replace_inspection("s1", make_inspection("i1", scroll_y=50))

        stored = self.repo.get_snapshot("s1", snapshot.snapshot_id)
        self.assertEqual(stored.inspection.preview.scroll_y, 0)
        self.assertEqual(stored.content_sha256, snapshot.content_sha256)

    def test_identical_data_reuses_snapshot_and_changed_data_creates_new_one(self):
        first = self.repo.freeze_snapshot("s1", "i1")
        again = self.repo.freeze_snapshot("s1", "i1")
        self.assertEqual(first.snapshot_id, again.snapshot_id)

        self.repo.replace_inspection("s1", make_inspection("i1", scroll_y=50))
        changed = self.repo.freeze_snapshot("s1", "i1")
        self.assertNotEqual(first.snapshot_id, changed.snapshot_id)

    def test_cannot_snapshot_or_read_another_sessions_evidence(self):
        with self.assertRaises(InspectionNotFoundError):
            self.repo.freeze_snapshot("s1", "i2")
        snapshot = self.repo.freeze_snapshot("s2", "i2")
        self.assertIsNone(self.repo.get_snapshot("s1", snapshot.snapshot_id))

    # -- version creation ---------------------------------------------------

    def test_version_numbers_increase_per_artifact_type(self):
        v1 = self.new_code_version()
        v2 = self.new_code_version(source_action="human_edit", parent_version_id=v1.version_id)
        plan = self.repo.create_artifact_version(
            "s1",
            artifact_type="test_plan",
            inspection_id="i1",
            source_action="ai_generated",
            content={"cases": []},
            canonical_text="# plan",
            approval_status="approved",
        )

        self.assertEqual((v1.version_number, v2.version_number), (1, 2))
        self.assertEqual(plan.version_number, 1)
        self.assertEqual(plan.approval_status, "approved")
        self.assertIsNotNone(plan.approved_at)
        self.assertEqual(v2.parent_version_id, v1.version_id)

    def test_listing_is_newest_first_and_detail_round_trips(self):
        self.new_code_version()
        self.new_code_version()
        summaries = self.repo.list_artifact_versions("s1", "playwright_code")
        self.assertEqual([s.version_number for s in summaries], [2, 1])

        detail = self.repo.get_artifact_version("s1", "playwright_code", 1)
        self.assertEqual(detail.content, CODE)
        self.assertTrue(detail.validation.passed)
        self.assertEqual(self.repo.get_head_artifact_version("s1", "playwright_code").version_number, 2)

    def test_code_can_never_be_created_approved(self):
        with self.assertRaises(ApprovalGateError):
            self.new_code_version(approval_status="approved")

    def test_links_to_other_sessions_are_rejected(self):
        foreign_version = self.new_code_version(session_id="s2")
        foreign_snapshot = self.repo.freeze_snapshot("s2", "i2")

        with self.assertRaises(ArtifactVersionNotFoundError):
            self.new_code_version(parent_version_id=foreign_version.version_id)
        with self.assertRaises(SnapshotNotFoundError):
            self.new_code_version(snapshot_id=foreign_snapshot.snapshot_id)
        self.assertIsNone(self.repo.get_artifact_version_by_id("s1", foreign_version.version_id))

    # -- approval gate ------------------------------------------------------

    def test_code_that_failed_validation_cannot_be_approved(self):
        bad = self.new_code_version(validation=report(False))
        with self.assertRaises(ApprovalGateError):
            self.repo.decide_artifact_version("s1", bad.version_id, "approve")
        # Rejecting it is always allowed.
        rejected = self.repo.decide_artifact_version("s1", bad.version_id, "reject", "unsafe")
        self.assertEqual(rejected.approval_status, "rejected")
        self.assertIsNone(rejected.approved_at)

    def test_valid_code_is_approved_exactly_once(self):
        good = self.new_code_version()
        approved = self.repo.decide_artifact_version("s1", good.version_id, "approve")
        self.assertEqual(approved.approval_status, "approved")
        self.assertIsNotNone(approved.approved_at)

        with self.assertRaises(ApprovalGateError):
            self.repo.decide_artifact_version("s1", good.version_id, "approve")
        with self.assertRaises(ApprovalGateError):
            self.repo.decide_artifact_version("s1", good.version_id, "reject")

    def test_rejected_version_cannot_be_approved_later(self):
        version = self.new_code_version()
        self.repo.decide_artifact_version("s1", version.version_id, "reject")
        with self.assertRaises(ApprovalGateError):
            self.repo.decide_artifact_version("s1", version.version_id, "approve")

    def test_cannot_decide_another_sessions_version(self):
        foreign = self.new_code_version(session_id="s2")
        with self.assertRaises(ArtifactVersionNotFoundError):
            self.repo.decide_artifact_version("s1", foreign.version_id, "approve")

    def test_approving_one_version_does_not_approve_the_next(self):
        v1 = self.new_code_version()
        self.repo.decide_artifact_version("s1", v1.version_id, "approve")
        v2 = self.new_code_version(source_action="human_edit", parent_version_id=v1.version_id)
        self.assertEqual(v2.approval_status, "pending_review")
        self.assertIsNone(v2.approved_at)


if __name__ == "__main__":
    unittest.main()