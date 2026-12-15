import asyncio
import unittest
from unittest.mock import patch

import backend.app.execution as execution
from backend.app.schemas.artifacts import CodeArtifactPayload
from runner.executor import SandboxRunOutput


CODE = CodeArtifactPayload(
    page_object_filename="pages/login_page.py",
    page_object_code="VALUE = 1\n",
    test_spec_filename="tests/test_login.py",
    test_spec_code="def test_tc_001_x():\n    assert True\n",
    element_bindings={},
)


def _run(**overrides):
    defaults = dict(
        session_id="s1",
        code_version_id="cv-1",
        target_url="http://127.0.0.1:8080/v1/",
        code_payload=CODE,
    )
    defaults.update(overrides)
    return asyncio.run(execution.execute_approved_code(**defaults))


class ExecutionControllerTests(unittest.TestCase):
    def test_maps_cases_counts_and_keeps_execution_time(self):
        output = SandboxRunOutput(
            exit_code=1, timed_out=False, execution_duration_ms=1234.5, stdout="out", stderr="err",
            report={
                "blocked_origins": ["http://evil.test"],
                "cases": [
                    {"test_id": "TC-001", "title": "test_tc_001_x", "status": "passed", "duration_ms": 10.0},
                    {"test_id": "TC-002", "title": "test_tc_002_y", "status": "failed", "duration_ms": 20.0,
                     "error_message": "AssertionError", "traceback": "tb", "screenshot_base64": "aGk="},
                ],
            },
        )
        with patch.object(execution, "run_isolated_pytest", return_value=output):
            detail = _run(test_ids=["TC-001", "TC-002"])

        self.assertEqual(detail.status, "failed")
        self.assertEqual(detail.execution_duration_ms, 1234.5)
        self.assertEqual((detail.passed_count, detail.failed_count, detail.total_count), (1, 1, 2))
        self.assertEqual(detail.blocked_origins, ["http://evil.test"])
        self.assertEqual(detail.cases[1].screenshot_base64, "aGk=")

    def test_all_passing_run_is_passed(self):
        output = SandboxRunOutput(
            exit_code=0, timed_out=False, execution_duration_ms=42.0, stdout="", stderr="",
            report={"blocked_origins": [], "cases": [
                {"test_id": "TC-001", "title": "t", "status": "passed", "duration_ms": 5.0},
            ]},
        )
        with patch.object(execution, "run_isolated_pytest", return_value=output):
            detail = _run()
        self.assertEqual(detail.status, "passed")
        self.assertEqual(detail.passed_count, 1)

    def test_timeout_is_reported_as_timeout(self):
        output = SandboxRunOutput(
            exit_code=-1, timed_out=True, execution_duration_ms=90000.0, stdout="", stderr="killed", report=None,
        )
        with patch.object(execution, "run_isolated_pytest", return_value=output):
            detail = _run()
        self.assertEqual(detail.status, "timeout")

    def test_worker_crash_is_reported_as_error(self):
        with patch.object(execution, "run_isolated_pytest", side_effect=RuntimeError("boom")):
            detail = _run()
        self.assertEqual(detail.status, "error")
        self.assertIn("boom", detail.stderr)
        self.assertEqual(detail.total_count, 0)


if __name__ == "__main__":
    unittest.main()
