import ast
import os
import stat
import tempfile
import unittest
from pathlib import Path

from runner.conftest_template import CONFTEST_TEMPLATE
from runner.executor import (
    _ENV_ALLOWLIST,
    _k_expression,
    _validate_sandbox_filename,
    build_sanitized_env,
    run_isolated_pytest,
    write_sandbox_workspace,
)


SENSITIVE_VARS = ("OLLAMA_URL", "DATABASE_PATH", "OPENAI_API_KEY", "MY_SECRET", "AUTH_TOKEN")


class SanitizedEnvTests(unittest.TestCase):
    def test_strips_secrets_and_sets_sandbox_controls(self):
        report_path = Path(tempfile.gettempdir()) / "report.json"
        for key in SENSITIVE_VARS:
            os.environ[key] = "sensitive"
        try:
            env = build_sanitized_env("http://127.0.0.1:8080", report_path)
        finally:
            for key in SENSITIVE_VARS:
                os.environ.pop(key, None)

        for key in SENSITIVE_VARS:
            self.assertNotIn(key, env)
        self.assertEqual(env["WTA_ALLOWED_ORIGIN"], "http://127.0.0.1:8080")
        # str(Path) is platform-native (backslashes on Windows), so compare against it.
        self.assertEqual(env["WTA_REPORT_PATH"], str(report_path))

    def test_keeps_only_allowlisted_runtime_variables(self):
        env = build_sanitized_env("http://localhost:9000", Path("/tmp/r.json"))
        sandbox_controls = {"WTA_ALLOWED_ORIGIN", "WTA_REPORT_PATH", "WTA_SLOW_MO", "WTA_TEST_TIMEOUT_MS"}
        for name in env:
            if name in sandbox_controls:
                continue
            self.assertIn(name.upper(), _ENV_ALLOWLIST)


class SandboxFilenameTests(unittest.TestCase):
    def test_rejects_unsafe_filenames(self):
        for bad in ("/etc/pwn.py", "../escape.py", "C:/win.py", "conftest.py", "nope.txt", ""):
            with self.assertRaises(ValueError):
                _validate_sandbox_filename(bad, "f")

    def test_accepts_nested_relative_python_path(self):
        self.assertEqual(_validate_sandbox_filename("pages/login_page.py", "f"), "pages/login_page.py")


class KExpressionTests(unittest.TestCase):
    def test_normalizes_and_deduplicates_test_ids(self):
        self.assertEqual(_k_expression(["TC-001", "TC-002"]), "tc_001 or tc_002")
        self.assertEqual(_k_expression(["TC-001", "TC-001"]), "tc_001")
        self.assertIsNone(_k_expression(None))
        self.assertIsNone(_k_expression([" "]))


class WorkspaceTests(unittest.TestCase):
    def test_writes_conftest_pom_spec_readonly_with_packages(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            spec_rel = write_sandbox_workspace(
                workspace,
                page_object_filename="pages/login_page.py",
                page_object_code="VALUE = 1\n",
                test_spec_filename="tests/test_login.py",
                test_spec_code="def test_tc_001_x():\n    assert True\n",
            )
            self.assertEqual(spec_rel, "tests/test_login.py")
            self.assertTrue((workspace / "conftest.py").is_file())
            self.assertTrue((workspace / "pages" / "__init__.py").is_file())
            pom = workspace / "pages" / "login_page.py"
            self.assertTrue(pom.is_file())
            # Generated code is locked read-only so a test cannot rewrite its own locators.
            self.assertFalse(pom.stat().st_mode & stat.S_IWUSR)

    def test_rejects_conftest_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                write_sandbox_workspace(
                    Path(tmp),
                    page_object_filename="conftest.py",
                    page_object_code="x = 1\n",
                    test_spec_filename="tests/test_login.py",
                    test_spec_code="def test_x():\n    assert True\n",
                )


class ConftestTemplateTests(unittest.TestCase):
    def test_template_is_valid_python(self):
        ast.parse(CONFTEST_TEMPLATE)


class IsolatedExecutionEncodingTests(unittest.TestCase):
    def test_host_python_runs_pytest_and_decodes_unicode_failure_output(self):
        output = run_isolated_pytest(
            target_url="http://127.0.0.1:8765/",
            page_object_filename="pages/sample_page.py",
            page_object_code="VALUE = 1\n",
            test_spec_filename="tests/test_unicode.py",
            test_spec_code='def test_tc_001_unicode():\n    assert False, "2 \\u00d7 locator mismatch"\n',
        )
        self.assertIsInstance(output.stdout, str)
        self.assertIsInstance(output.stderr, str)
        self.assertIn("locator mismatch", output.stdout)
        self.assertIsNotNone(output.report)
        self.assertEqual(output.report["cases"][0]["status"], "failed")


if __name__ == "__main__":
    unittest.main()
