"""HTTP tests for version listing, diff, non-destructive restore and the generic approve gate."""

import unittest

from backend.app.routes.versions import router as versions_router
from backend.tests.phase2_fixtures import CODE, PLAN, Phase2Env


BASE = "/sessions/{sid}/artifacts/{type}"

EDITED = {**CODE, "test_spec_code": "def test_login(page):\n    assert page\n"}


class VersionsApiTests(unittest.TestCase):
    def setUp(self):
        self.env = Phase2Env(versions_router)
        self.env.seed_session("s1")
        self.env.seed_session("s2")
        self.client = self.env.client

    def tearDown(self):
        self.env.close()

    def url(self, suffix="", sid="s1", artifact="playwright_code"):
        return BASE.format(sid=sid, type=artifact) + suffix

    def two_code_versions(self):
        v1 = self.env.approve("s1", self.env.save_version())
        v2 = self.env.save_version(content=EDITED, source_action="human_edit",
                                   parent_version_id=v1.version_id)
        return v1, v2

    # -- list / get ---------------------------------------------------------

    def test_list_is_newest_first(self):
        self.two_code_versions()
        response = self.client.get(self.url("/versions"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual([v["version_number"] for v in response.json()], [2, 1])
        self.assertNotIn("content", response.json()[0])

    def test_unknown_session_and_bad_type(self):
        self.assertEqual(self.client.get(self.url("/versions", sid="nope")).status_code, 404)
        self.assertEqual(self.client.get(self.url("/versions", artifact="secrets")).status_code, 422)

    def test_get_detail_and_missing_version(self):
        self.two_code_versions()
        detail = self.client.get(self.url("/versions/1")).json()
        self.assertEqual(detail["content"], CODE)
        self.assertTrue(detail["validation"]["passed"])
        self.assertIn("# ===== Test Spec: test_login.py =====", detail["canonical_text"])
        self.assertEqual(self.client.get(self.url("/versions/9")).status_code, 404)

    def test_versions_are_not_visible_across_sessions(self):
        self.two_code_versions()
        self.assertEqual(self.client.get(self.url("/versions", sid="s2")).json(), [])
        self.assertEqual(self.client.get(self.url("/versions/1", sid="s2")).status_code, 404)

    # -- diff ---------------------------------------------------------------

    def test_diff_has_line_numbers_and_full_mode(self):
        self.two_code_versions()
        diff = self.client.get(self.url("/diff"), params={"from_version": 1, "to_version": 2}).json()

        added = [l for l in diff["lines"] if l["kind"] == "added"]
        removed = [l for l in diff["lines"] if l["kind"] == "removed"]
        self.assertEqual([l["text"] for l in added], ["    assert page"])
        self.assertEqual([l["text"] for l in removed], ["    pass"])
        self.assertIsNotNone(added[0]["new_line_no"])
        self.assertIn("--- playwright_code_v1", diff["unified_diff"])

        full = self.client.get(
            self.url("/diff"), params={"from_version": 1, "to_version": 2, "full": True},
        ).json()
        self.assertGreater(len(full["lines"]), len(diff["lines"]))

    def test_diff_validation_errors(self):
        self.two_code_versions()
        self.assertEqual(
            self.client.get(self.url("/diff"), params={"from_version": 0, "to_version": 2}).status_code,
            422,
        )
        self.assertEqual(
            self.client.get(self.url("/diff"), params={"from_version": 1, "to_version": 7}).status_code,
            404,
        )

    # -- restore ------------------------------------------------------------

    def test_restore_v1_creates_new_unapproved_head(self):
        v1, v2 = self.two_code_versions()
        response = self.client.post(self.url("/versions/1/restore"))
        self.assertEqual(response.status_code, 200)

        restored = response.json()
        self.assertEqual(restored["version_number"], 3)
        self.assertEqual(restored["source_action"], "restored")
        self.assertEqual(restored["approval_status"], "pending_review")
        self.assertIsNone(restored["approved_at"])
        self.assertEqual(restored["restored_from_version_id"], v1.version_id)
        self.assertEqual(restored["parent_version_id"], v2.version_id)
        self.assertEqual(restored["content"], CODE)

        # History untouched.
        self.assertEqual(self.client.get(self.url("/versions/1")).json()["approval_status"], "approved")
        self.assertEqual([v["version_number"] for v in self.client.get(self.url("/versions")).json()], [3, 2, 1])

    def test_restoring_head_or_missing_version_is_refused(self):
        self.two_code_versions()
        self.assertEqual(self.client.post(self.url("/versions/2/restore")).status_code, 409)
        self.assertEqual(self.client.post(self.url("/versions/5/restore")).status_code, 404)
        self.assertEqual(self.client.post(self.url("/versions/1/restore", sid="s2")).status_code, 404)

    # -- generic approve gate -----------------------------------------------

    def test_restored_test_plan_can_be_reapproved_once(self):
        self.env.save_version(artifact_type="test_plan", approval_status="approved")
        self.env.save_version(artifact_type="test_plan", content={**PLAN, "testing_goal": "Other"},
                              approval_status="approved")
        restored = self.client.post(self.url("/versions/1/restore", artifact="test_plan")).json()
        self.assertEqual(restored["approval_status"], "pending_review")

        approve = self.url("/versions/3/approve", artifact="test_plan")
        response = self.client.post(approve, json={"decision": "approve", "note": "back to v1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["approval_status"], "approved")
        self.assertEqual(self.client.post(approve, json={"decision": "approve"}).status_code, 409)

    def test_code_that_failed_validation_cannot_be_approved(self):
        self.env.save_version(passed=False)
        approve = self.url("/versions/1/approve")
        self.assertEqual(self.client.post(approve, json={"decision": "approve"}).status_code, 409)
        rejected = self.client.post(approve, json={"decision": "reject", "note": "unsafe"})
        self.assertEqual(rejected.json()["approval_status"], "rejected")
        self.assertEqual(self.client.post(approve, json={"decision": "approve"}).status_code, 409)

    def test_unknown_decision_is_rejected(self):
        self.env.save_version()
        response = self.client.post(self.url("/versions/1/approve"), json={"decision": "force"})
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()