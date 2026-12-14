import unittest

from backend.app.maintenance.diff_engine import (
    AMBIGUITY_MARGIN,
    CLEAR_CONFIDENCE_THRESHOLD,
    diff_inspections,
    score_candidate,
)


def element(element_id, role, tag, attributes, accessible_name, ancestor_path, strategy, match_count=1, box=None):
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
        "bounding_box": box,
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
REMEMBER = element("E9", "checkbox", "input",
    {"data-testid": "remember-me", "id": "remember-me", "name": "remember", "type": "checkbox"},
    "Remember me", FORM, {"kind": "testid", "value": "remember-me"})


class ScoreCandidateTests(unittest.TestCase):
    def test_renamed_locator_scores_high_with_full_signal_breakdown(self):
        evidence = score_candidate(EMAIL_V1, EMAIL_V2)
        self.assertGreaterEqual(evidence.total_score, CLEAR_CONFIDENCE_THRESHOLD)
        self.assertEqual(
            set(evidence.signal_scores),
            {"attr", "text", "role_tag", "dom_path", "spatial"},
        )
        self.assertEqual(evidence.signal_scores["text"], 1.0)
        self.assertEqual(evidence.signal_scores["role_tag"], 1.0)
        self.assertEqual(evidence.python_locator, 'self.page.get_by_test_id("account-email-field")')

    def test_unrelated_element_scores_low(self):
        self.assertLess(score_candidate(EMAIL_V1, REMEMBER).total_score, CLEAR_CONFIDENCE_THRESHOLD)


class DiffInspectionsTests(unittest.TestCase):
    def setUp(self):
        self.bindings = {"email_input": "E1", "password_input": "E2", "submit_button": "E3", "remember_checkbox": "E9"}
        self.affected = {"E1": ["TC-001"], "E3": ["TC-001"]}
        self.items = {
            item.pom_property_name: item
            for item in diff_inspections(
                baseline_elements=[EMAIL_V1, PASSWORD, SUBMIT_V1, REMEMBER],
                rescan_elements=[EMAIL_V2, PASSWORD, MEMBER_BTN, GUEST_BTN],
                element_bindings=self.bindings,
                affected_tests_by_element=self.affected,
            )
        }

    def test_identical_locator_is_unchanged(self):
        self.assertEqual(self.items["password_input"].status, "unchanged")

    def test_renamed_locator_is_clear_with_recommendation(self):
        item = self.items["email_input"]
        self.assertEqual(item.status, "locator_changed_clear")
        self.assertIsNotNone(item.recommended_candidate)
        self.assertEqual(item.recommended_candidate.rescan_element_id, "R1")
        self.assertGreaterEqual(item.score_margin, AMBIGUITY_MARGIN)
        self.assertEqual(item.affected_test_ids, ["TC-001"])

    def test_two_similar_buttons_are_ambiguous(self):
        item = self.items["submit_button"]
        self.assertEqual(item.status, "ambiguous")
        self.assertIsNone(item.recommended_candidate)
        self.assertGreaterEqual(len(item.candidates), 2)

    def test_absent_element_is_removed(self):
        self.assertEqual(self.items["remember_checkbox"].status, "removed")

    def test_missing_baseline_binding_is_removed(self):
        items = diff_inspections(
            baseline_elements=[EMAIL_V1],
            rescan_elements=[EMAIL_V2],
            element_bindings={"ghost": "E404"},
            affected_tests_by_element={},
        )
        self.assertEqual(items[0].status, "removed")


if __name__ == "__main__":
    unittest.main()
