import unittest

from backend.app.schemas.artifacts import CodeArtifactPayload
from backend.app.validators.assertion_auditor import audit_assertion_integrity, extract_assertions
from backend.app.validators.code_validator import validate_generated_code


BASELINE_SPEC = '''
from playwright.sync_api import Page, expect
from pages.login_page import LoginPage


def test_tc_001_invalid_login_shows_error(page: Page) -> None:
    login_page = LoginPage(page)
    login_page.submit("bad@example.com", "123")
    expect(login_page.status_message).to_have_text("Invalid email or password.")
    expect(login_page.sign_in_button).to_be_visible()
'''

BASELINE_POM = '''
from playwright.sync_api import Page


class LoginPage:
    def __init__(self, page: Page) -> None:
        self.page = page
        self.status_message = self.page.locator("#status-message")
        self.sign_in_button = self.page.get_by_role("button", name="Sign In", exact=True)

    def submit(self, email: str, password: str) -> None:
        self.sign_in_button.click()
'''

FROZEN_ELEMENTS = [
    {
        "element_id": "E1",
        "label": 'status "Message"',
        "role": "status",
        "locator_strategy": {"kind": "css", "selector": "#status-message"},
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


class AssertionAuditorStage4Tests(unittest.TestCase):
    def test_extracts_standard_and_negated_expect_assertions(self):
        spec = '''
def test_tc_001(page):
    expect(page.status).to_have_text("OK")
    expect(page.error).not_to_be_visible()
    expect(page.banner).not_.to_contain_text("Fail")
'''
        assertions = extract_assertions(spec)
        self.assertEqual([a.matcher for a in assertions], ["to_have_text", "not_to_be_visible", "not_to_contain_text"])
        self.assertEqual([a.negated for a in assertions], [False, True, True])
        self.assertEqual([a.strength for a in assertions], [4, 1, 3])

    def test_intact_or_strengthened_assertions_pass(self):
        strengthened = BASELINE_SPEC + '    expect(login_page.sign_in_button).to_be_enabled()\n'
        intact, findings = audit_assertion_integrity(BASELINE_SPEC, strengthened)
        self.assertTrue(intact)
        self.assertEqual(findings, [])

    def test_catches_weakened_matcher_tier(self):
        weakened = BASELINE_SPEC.replace(
            'to_have_text("Invalid email or password.")',
            'to_be_visible()',
        )
        intact, findings = audit_assertion_integrity(BASELINE_SPEC, weakened)
        self.assertFalse(intact)
        self.assertTrue(any("weakened assertion strength" in f for f in findings))

    def test_catches_deleted_test_dropped_assertion_and_skip_bypass(self):
        skipped = BASELINE_SPEC.replace(
            "def test_tc_001_invalid_login_shows_error",
            "@pytest.mark.skip(reason='flaky')\ndef test_tc_001_invalid_login_shows_error",
        )
        intact, findings = audit_assertion_integrity(BASELINE_SPEC, skipped)
        self.assertFalse(intact)
        self.assertTrue(any("@skip" in f for f in findings))

        dropped = BASELINE_SPEC.replace(
            '    expect(login_page.status_message).to_have_text("Invalid email or password.")\n',
            '',
        )
        intact2, findings2 = audit_assertion_integrity(BASELINE_SPEC, dropped)
        self.assertFalse(intact2)
        self.assertTrue(any("reduced `expect(...)` assertions from 2 to 1" in f for f in findings2))

        deleted = "from playwright.sync_api import Page\n"
        intact3, findings3 = audit_assertion_integrity(BASELINE_SPEC, deleted)
        self.assertFalse(intact3)
        self.assertTrue(any("was removed" in f for f in findings3))

    def test_catches_polarity_flip_and_strict_literal_mutation(self):
        flipped = BASELINE_SPEC.replace("to_be_visible()", "not_to_be_visible()")
        intact, findings = audit_assertion_integrity(BASELINE_SPEC, flipped)
        self.assertFalse(intact)
        self.assertTrue(any("flipped polarity" in f for f in findings))

        altered_text = BASELINE_SPEC.replace("Invalid email or password.", "Welcome, bad@example.com")
        # Non-strict mode (human feedback revision) allows intentional text update at same tier:
        intact_rev, _ = audit_assertion_integrity(BASELINE_SPEC, altered_text, strict_literals=False)
        self.assertTrue(intact_rev)
        # Strict mode (maintenance locator repair) blocks silent expected-value changes:
        intact_maint, findings_maint = audit_assertion_integrity(
            BASELINE_SPEC, altered_text, strict_literals=True
        )
        self.assertFalse(intact_maint)
        self.assertTrue(any("altered assertion" in f for f in findings_maint))

    def test_integrates_with_validate_generated_code_in_revise_and_repair_modes(self):
        previous = CodeArtifactPayload(
            page_object_filename="pages/login_page.py",
            page_object_code=BASELINE_POM,
            test_spec_filename="tests/test_login.py",
            test_spec_code=BASELINE_SPEC,
            element_bindings={"status_message": "E1", "sign_in_button": "E2"},
        )
        weakened_payload = CodeArtifactPayload(
            page_object_filename="pages/login_page.py",
            page_object_code=BASELINE_POM,
            test_spec_filename="tests/test_login.py",
            test_spec_code=BASELINE_SPEC.replace(
                'to_have_text("Invalid email or password.")',
                'to_be_visible()',
            ),
            element_bindings={"status_message": "E1", "sign_in_button": "E2"},
        )

        # Structural weakening MUST block validation in BOTH revise and repair modes.
        rev_report = validate_generated_code(
            weakened_payload, FROZEN_ELEMENTS, ["TC-001"], previous_code=previous, strict_assertions=False
        )
        self.assertFalse(rev_report.passed)
        self.assertFalse(rev_report.assertions_intact)
        self.assertTrue(any("weakened assertion strength" in err for err in rev_report.errors))

        # Legitimate same-tier literal update is allowed in revise mode, blocked in repair mode.
        updated_literal = previous.model_copy(
            update={
                "test_spec_code": BASELINE_SPEC.replace(
                    "Invalid email or password.", "Please enter a valid email."
                )
            }
        )
        rev_literal = validate_generated_code(
            updated_literal, FROZEN_ELEMENTS, ["TC-001"], previous_code=previous, strict_assertions=False
        )
        self.assertTrue(rev_literal.passed)
        self.assertTrue(rev_literal.assertions_intact)

        repair_literal = validate_generated_code(
            updated_literal, FROZEN_ELEMENTS, ["TC-001"], previous_code=previous, strict_assertions=True
        )
        self.assertFalse(repair_literal.passed)
        self.assertFalse(repair_literal.assertions_intact)

    def test_catches_wildcard_regex_swallowed_try_except_and_dead_assertions(self):
        regex_cheat = "import re\n" + BASELINE_SPEC.replace(
            'to_have_text("Invalid email or password.")',
            'to_have_text(re.compile(".*"))',
        )
        intact_regex, findings_regex = audit_assertion_integrity(BASELINE_SPEC, regex_cheat)
        self.assertFalse(intact_regex)
        self.assertTrue(any("trivial match-all" in f for f in findings_regex))

        swallowed = '''
from playwright.sync_api import Page, expect
from pages.login_page import LoginPage


def test_tc_001_invalid_login_shows_error(page: Page) -> None:
    login_page = LoginPage(page)
    try:
        expect(login_page.status_message).to_have_text("Invalid email or password.")
    except Exception:
        pass
    expect(login_page.sign_in_button).to_be_visible()
'''
        intact_try, findings_try = audit_assertion_integrity(BASELINE_SPEC, swallowed)
        self.assertFalse(intact_try)
        self.assertTrue(any("try/except" in f for f in findings_try))

        early_return = '''
from playwright.sync_api import Page, expect
from pages.login_page import LoginPage


def test_tc_001_invalid_login_shows_error(page: Page) -> None:
    return
    expect(LoginPage(page).status_message).to_have_text("Invalid email or password.")
    expect(LoginPage(page).sign_in_button).to_be_visible()
'''
        intact_ret, findings_ret = audit_assertion_integrity(BASELINE_SPEC, early_return)
        self.assertFalse(intact_ret)
        self.assertTrue(any("unreachable expect" in f for f in findings_ret))

    def test_supports_class_based_tests_and_ignores_benign_timeout_kwarg(self):
        class_prev = '''
class TestLogin:
    def test_tc_001(self, page):
        expect(page.status).to_have_text("Invalid email")
'''
        class_with_timeout = '''
class TestLogin:
    def test_tc_001(self, page):
        expect(page.status).to_have_text("Invalid email", timeout=10000)
'''
        intact, findings = audit_assertion_integrity(class_prev, class_with_timeout, strict_literals=True)
        self.assertTrue(intact)
        self.assertEqual(findings, [])

        class_weakened = '''
class TestLogin:
    def test_tc_001(self, page):
        expect(page.status).to_be_visible()
'''
        intact2, findings2 = audit_assertion_integrity(class_prev, class_weakened)
        self.assertFalse(intact2)
        self.assertTrue(any("TestLogin.test_tc_001" in f for f in findings2))

    def test_catches_evasive_wildcards_control_flow_bypasses_and_target_swaps(self):
        evasive = [
            'import re\n' + BASELINE_SPEC.replace('to_have_text("Invalid email or password.")', 'to_have_text(re.compile(".*?"))'),
            'import re\n' + BASELINE_SPEC.replace('to_have_text("Invalid email or password.")', 'to_have_text(re.compile("Invalid|"))'),
            'import re\n' + BASELINE_SPEC.replace(
                '    expect(login_page.status_message).to_have_text("Invalid email or password.")',
                '    pat = "(?s).*"\n    expect(login_page.status_message).to_have_text(re.compile(pattern=pat))',
            ),
            BASELINE_SPEC.replace(
                '    expect(login_page.status_message).to_have_text("Invalid email or password.")',
                '    if True is False:\n        expect(login_page.status_message).to_have_text("Invalid email or password.")',
            ),
            BASELINE_SPEC.replace(
                '    expect(login_page.status_message).to_have_text("Invalid email or password.")',
                '    while False:\n        expect(login_page.status_message).to_have_text("Invalid email or password.")',
            ),
            BASELINE_SPEC.replace(
                '    expect(login_page.status_message).to_have_text("Invalid email or password.")',
                '    with pytest.raises(AssertionError):\n        expect(login_page.status_message).to_have_text("Invalid email or password.")',
            ),
            BASELINE_SPEC.replace(
                '    expect(login_page.status_message).to_have_text("Invalid email or password.")',
                '    _ = lambda: expect(login_page.status_message).to_have_text("Invalid email or password.")',
            ),
            'pytestmark = pytest.mark.skip\n' + BASELINE_SPEC,
        ]
        for cheat in evasive:
            intact, _ = audit_assertion_integrity(BASELINE_SPEC, cheat, strict_literals=False)
            self.assertFalse(intact, f"Expected audit violation for:\n{cheat}")

        # Strict repair catches target swap even with identical literal.
        swapped = BASELINE_SPEC.replace("expect(login_page.status_message)", "expect(login_page.sign_in_button)")
        intact_swap, _ = audit_assertion_integrity(BASELINE_SPEC, swapped, strict_literals=True)
        self.assertFalse(intact_swap)

        # Legitimate refactor into a called module helper passes without false positive.
        refactored = (
            "from playwright.sync_api import Page, expect\nfrom pages.login_page import LoginPage\n\n"
            'def _assert_error(lp):\n    expect(lp.status_message).to_have_text("Invalid email or password.")\n'
            "    expect(lp.sign_in_button).to_be_visible()\n\n"
            "def test_tc_001_invalid_login_shows_error(page: Page) -> None:\n"
            '    login_page = LoginPage(page)\n    login_page.submit("bad@example.com", "123")\n'
            "    _assert_error(login_page)\n"
        )
        intact_ref, findings_ref = audit_assertion_integrity(BASELINE_SPEC, refactored, strict_literals=False)
        self.assertTrue(intact_ref, findings_ref)

        # Newly added tests must also be audited for skips and trivial wildcards.
        added_skipped = BASELINE_SPEC + (
            "\n@pytest.mark.skip(reason='bypass')\n"
            "def test_tc_002_new(page: Page) -> None:\n"
            "    expect(LoginPage(page).sign_in_button).to_be_visible()\n"
        )
        intact_new_skip, findings_new_skip = audit_assertion_integrity(BASELINE_SPEC, added_skipped)
        self.assertFalse(intact_new_skip)
        self.assertTrue(any("newly added test `test_tc_002_new`" in f for f in findings_new_skip))

        added_wild = "import re\n" + BASELINE_SPEC + (
            "\ndef test_tc_002_wild(page: Page) -> None:\n"
            '    expect(LoginPage(page).status_message).to_have_text(re.compile(".*"))\n'
        )
        intact_new_wild, _ = audit_assertion_integrity(BASELINE_SPEC, added_wild)
        self.assertFalse(intact_new_wild)
