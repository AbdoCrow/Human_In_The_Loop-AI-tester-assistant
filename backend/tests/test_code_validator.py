import unittest

from backend.app.schemas.artifacts import CodeArtifactPayload
from backend.app.validators.code_validator import validate_generated_code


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
    {
        "element_id": "E3",
        "label": 'button "Duplicate"',
        "role": "button",
        "locator_strategy": {"kind": "css", "selector": ".dup"},
        "match_count": 2,
    },
]

VALID_POM = '''
from playwright.sync_api import Locator, Page


class LoginPage:
    def __init__(self, page: Page) -> None:
        self.page = page
        self.email_input: Locator = self.page.get_by_test_id("login-email")
        self.sign_in_button = self.page.get_by_role("button", name="Sign In", exact=True)

    def open(self, url: str) -> None:
        self.page.goto(url)

    def submit_email(self, email: str) -> None:
        self.email_input.fill(email)
        self.sign_in_button.click()
'''

VALID_SPEC = '''
from playwright.sync_api import Page, expect
from pages.login_page import LoginPage


def test_tc_001_login_visible(page: Page) -> None:
    login_page = LoginPage(page)
    login_page.open("http://127.0.0.1:8080/v1/")
    login_page.submit_email("user@example.com")
    expect(login_page.sign_in_button).to_be_visible()
'''


def make_payload(
    *,
    pom: str = VALID_POM,
    spec: str = VALID_SPEC,
    bindings: dict[str, str] | None = None,
) -> CodeArtifactPayload:
    return CodeArtifactPayload(
        page_object_filename="pages/login_page.py",
        page_object_code=pom,
        test_spec_filename="tests/test_login.py",
        test_spec_code=spec,
        element_bindings=bindings if bindings is not None else {
            "email_input": "E1",
            "sign_in_button": "E2",
        },
    )


class CodeValidatorStage3Tests(unittest.TestCase):
    def test_valid_pom_and_spec_pass_all_four_layers(self):
        report = validate_generated_code(make_payload(), FROZEN_ELEMENTS, ["TC-001"])
        self.assertTrue(report.passed)
        self.assertTrue(report.syntax_ok)
        self.assertTrue(report.security_ok)
        self.assertTrue(report.pom_structure_ok)
        self.assertTrue(report.locators_verified)
        self.assertEqual(report.errors, [])
        self.assertEqual(len(report.locator_checks), 2)
        self.assertTrue(all(check.status == "verified_unique" for check in report.locator_checks))

    def test_layer1_catches_syntax_error_with_line_number(self):
        report = validate_generated_code(
            make_payload(pom="class LoginPage:\n    def __init__(self, page\n"),
            FROZEN_ELEMENTS,
            ["TC-001"],
        )
        self.assertFalse(report.passed)
        self.assertFalse(report.syntax_ok)
        self.assertTrue(any("SyntaxError" in err for err in report.errors))

    def test_layer2_blocks_dangerous_imports_calls_attributes_and_sleep(self):
        evil_spec = VALID_SPEC + "\nimport os\nos.system('whoami')\n"
        report = validate_generated_code(make_payload(spec=evil_spec), FROZEN_ELEMENTS, ["TC-001"])
        self.assertFalse(report.passed)
        self.assertFalse(report.security_ok)
        self.assertTrue(any("import of `os`" in err for err in report.errors))
        self.assertTrue(any(".system" in err for err in report.errors))

        dunder_escape = VALID_SPEC + "\n_ = ().__class__.__mro__[1].__subclasses__()\n"
        report2 = validate_generated_code(make_payload(spec=dunder_escape), FROZEN_ELEMENTS, ["TC-001"])
        self.assertFalse(report2.security_ok)
        self.assertTrue(any("__subclasses__" in err for err in report2.errors))

        sleep_spec = "import time\n" + VALID_SPEC + "\ntime.sleep(1)\n"
        report3 = validate_generated_code(make_payload(spec=sleep_spec), FROZEN_ELEMENTS, ["TC-001"])
        self.assertFalse(report3.security_ok)
        self.assertTrue(any(".sleep" in err for err in report3.errors))

    def test_layer3_enforces_pom_separation_coverage_and_real_assertions(self):
        bad_spec = '''
from playwright.sync_api import Page
from pages.login_page import LoginPage


def test_unrelated_name(page: Page) -> None:
    login_page = LoginPage(page)
    page.locator("#raw-selector").click()
    assert True
'''
        report = validate_generated_code(make_payload(spec=bad_spec), FROZEN_ELEMENTS, ["TC-001"])
        self.assertFalse(report.passed)
        self.assertFalse(report.pom_structure_ok)
        self.assertTrue(any("TC-001" in err for err in report.errors))
        self.assertTrue(any("raw `page.locator" in err for err in report.errors))
        self.assertTrue(any("tautological assertion" in err for err in report.errors))
        self.assertTrue(any("expect(...)" in err for err in report.errors))

    def test_layer4_catches_hallucinated_and_smuggled_locators(self):
        hallucinated_pom = VALID_POM.replace('get_by_test_id("login-email")', 'locator("#invented-id")')
        report = validate_generated_code(make_payload(pom=hallucinated_pom), FROZEN_ELEMENTS, ["TC-001"])
        self.assertFalse(report.passed)
        self.assertFalse(report.locators_verified)
        self.assertTrue(any("Locator mismatch for `email_input`" in err for err in report.errors))

        smuggled_pom = VALID_POM + '\n    def sneak(self):\n        self.page.locator("#secret").click()\n'
        report2 = validate_generated_code(make_payload(pom=smuggled_pom), FROZEN_ELEMENTS, ["TC-001"])
        self.assertFalse(report2.locators_verified)
        self.assertTrue(any("Unbound Playwright locator call" in err for err in report2.errors))

    def test_layer4_rejects_non_unique_element_binding(self):
        dup_pom = '''
from playwright.sync_api import Page


class LoginPage:
    def __init__(self, page: Page) -> None:
        self.page = page
        self.dup_button = self.page.locator(".dup")
'''
        dup_spec = '''
from playwright.sync_api import Page, expect
from pages.login_page import LoginPage


def test_tc_001_dup(page: Page) -> None:
    lp = LoginPage(page)
    expect(lp.dup_button).to_be_visible()
'''
        report = validate_generated_code(
            make_payload(pom=dup_pom, spec=dup_spec, bindings={"dup_button": "E3"}),
            FROZEN_ELEMENTS,
            ["TC-001"],
        )
        self.assertFalse(report.passed)
        self.assertFalse(report.locators_verified)
        self.assertEqual(report.locator_checks[0].status, "non_unique")
        self.assertEqual(report.locator_checks[0].match_count, 2)

    def test_layer2_blocks_alias_importorskip_traceback_evaluate_and_unsafe_filenames(self):
        bypasses = [
            "f = eval\nf('1')\n",
            "pytest.importorskip('subprocess').run(['echo', 'x'])\n",
            "import typing\ntyping.get_type_hints(lambda x: x)\n",
            "try:\n    1 / 0\nexcept Exception as e:\n    _ = e.__traceback__.tb_frame.f_globals\n",
            "from playwright.sync_api import sync_playwright\n",
            "from .login_page import *\n",
        ]
        for snippet in bypasses:
            spec = "import pytest\n" + VALID_SPEC + "\n" + snippet
            report = validate_generated_code(make_payload(spec=spec), FROZEN_ELEMENTS, ["TC-001"])
            self.assertFalse(report.security_ok, f"Expected security failure for: {snippet!r}")
            self.assertFalse(report.passed)

        eval_spec = VALID_SPEC + '\n    login_page.page.evaluate("fetch(\'https://evil.com\')")\n'
        self.assertFalse(validate_generated_code(make_payload(spec=eval_spec), FROZEN_ELEMENTS, ["TC-001"]).security_ok)

        for bad_po, bad_spec in (
            ("C:/evil.py", "tests/test_login.py"),
            ("pages/conftest.py", "tests/test_login.py"),
            ("pages/login_page.py", "../../backend/app/main.py"),
        ):
            payload = make_payload().model_copy(
                update={"page_object_filename": bad_po, "test_spec_filename": bad_spec}
            )
            report = validate_generated_code(payload, FROZEN_ELEMENTS, ["TC-001"])
            self.assertFalse(report.security_ok, f"Expected filename rejection for {(bad_po, bad_spec)}")
            self.assertFalse(report.passed)

    def test_layer3_and_layer4_block_smuggled_locators_bad_matchers_dropped_attrs_and_stem_imports(self):
        # 1. Spec calling `login_page.page.locator(...)` and JS `.to_contain(...)` (seen live).
        live_spec_bug = VALID_SPEC.replace(
            "expect(login_page.sign_in_button).to_be_visible()",
            'err = login_page.page.locator("#error-message").text_content()\n'
            '    expect(err).to_contain("Invalid")',
        )
        rep = validate_generated_code(make_payload(spec=live_spec_bug), FROZEN_ELEMENTS, ["TC-001"])
        self.assertFalse(rep.passed)
        self.assertFalse(rep.pom_structure_ok)
        self.assertTrue(any("login_page.page.locator" in e for e in rep.errors))
        self.assertTrue(any("unsupported Playwright assertion matcher" in e for e in rep.errors))

        # 2. POM smuggling locators via `page` param, alias, chained `.locator`, or legacy `self.page.click`.
        for extra in (
            '        self.ghost = page.locator("#ghost")\n',
            '    def s(self):\n        p = self.page\n        p.locator("#ghost").click()\n',
            '    def s(self):\n        self.email_input.locator("#ghost").click()\n',
            '    def s(self):\n        self.page.click("#ghost")\n',
        ):
            pom = VALID_POM + extra if extra.startswith("    def") else VALID_POM.replace(
                'self.sign_in_button = self.page.get_by_role("button", name="Sign In", exact=True)\n',
                'self.sign_in_button = self.page.get_by_role("button", name="Sign In", exact=True)\n' + extra,
            )
            r = validate_generated_code(make_payload(pom=pom), FROZEN_ELEMENTS, ["TC-001"])
            self.assertFalse(r.locators_verified, f"Expected locator rejection for {extra!r}")

        # 3. Undefined `self.<attr>` in POM method + dropped binding during strict repair.
        broken_pom = VALID_POM.replace('        self.email_input: Locator = self.page.get_by_test_id("login-email")\n', "")
        repaired = make_payload(pom=broken_pom, bindings={"sign_in_button": "E2"})
        r_repair = validate_generated_code(
            repaired, FROZEN_ELEMENTS, ["TC-001"], previous_code=make_payload(), strict_assertions=True
        )
        self.assertFalse(r_repair.passed)
        self.assertTrue(any("undefined attribute `self.email_input`" in e for e in r_repair.errors))
        self.assertTrue(any("dropped existing Page Object locator binding" in e for e in r_repair.errors))

        # 4. Bare stem import `from login_page import LoginPage` rejected for `pages/login_page.py`.
        stem_spec = VALID_SPEC.replace("from pages.login_page import LoginPage", "from login_page import LoginPage")
        r_stem = validate_generated_code(make_payload(spec=stem_spec), FROZEN_ELEMENTS, ["TC-001"])
        self.assertFalse(r_stem.security_ok)

        # 5. Raw locator hidden inside module-level helper in spec + constant `expect("ok")` rejected.
        helper_spec = (
            "from playwright.sync_api import Page, expect\n"
            "from pages.login_page import LoginPage\n\n"
            'def _sneak(page: Page):\n    return page.locator("#hidden")\n\n'
            "def test_tc_001_helper(page: Page) -> None:\n"
            "    lp = LoginPage(page)\n    _sneak(page)\n"
            "    expect(lp.sign_in_button).to_be_visible()\n"
        )
        r_helper = validate_generated_code(make_payload(spec=helper_spec), FROZEN_ELEMENTS, ["TC-001"])
        self.assertFalse(r_helper.pom_structure_ok)
        self.assertTrue(any("page.locator" in e for e in r_helper.errors))

        const_expect = VALID_SPEC.replace(
            "expect(login_page.sign_in_button).to_be_visible()",
            'expect("ok").to_have_text("ok")',
        )
        r_const = validate_generated_code(make_payload(spec=const_expect), FROZEN_ELEMENTS, ["TC-001"])
        self.assertFalse(r_const.pom_structure_ok)
        self.assertTrue(any("non-UI literal" in e for e in r_const.errors))
