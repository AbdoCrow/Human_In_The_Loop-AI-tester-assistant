"""Isolated Playwright test execution worker (restricted child subprocess).

Owner: Member 2 (Browser Runner, Sandbox & Maintenance Engine Lead)
"""

from dataclasses import dataclass
from pathlib import Path


DEFAULT_EXECUTION_TIMEOUT_SECONDS = 90


@dataclass(frozen=True)
class SandboxRunOutput:
    exit_code: int
    timed_out: bool
    execution_duration_ms: float
    stdout: str
    stderr: str
    report: dict[str, object] | None


def build_sanitized_env(target_origin: str, report_path: Path) -> dict[str, str]:
    """Build a minimal environment dictionary stripped of API keys, DB paths, and secrets.

    TODO(Member 2):
    - Keep only OS runtime variables required to launch headed Chromium on Windows/Linux
      (e.g. `SYSTEMROOT`, `TEMP`, `TMP`, `LOCALAPPDATA`, `USERPROFILE`, `PLAYWRIGHT_BROWSERS_PATH`).
    - Explicitly exclude `OLLAMA_URL`, `DATABASE_PATH`, `*API_KEY*`, `*SECRET*`, `*TOKEN*`.
    - Pass `WTA_ALLOWED_ORIGIN=target_origin` and `WTA_REPORT_PATH=str(report_path)`.
    """
    raise NotImplementedError("TODO(Member 2): implement build_sanitized_env")


def write_sandbox_workspace(
    workspace_dir: Path,
    *,
    page_object_filename: str,
    page_object_code: str,
    test_spec_filename: str,
    test_spec_code: str,
) -> None:
    """Write read-only POM, test spec, and controlled `conftest.py` into an ephemeral temp folder.

    TODO(Member 2):
    - Validate filenames have no path traversal (`..`, slashes).
    - Write `conftest.py` from `runner/conftest_template.py`.
    - Mark generated POM and spec files read-only before execution.
    """
    raise NotImplementedError("TODO(Member 2): implement write_sandbox_workspace")


def run_isolated_pytest(
    *,
    target_url: str,
    page_object_filename: str,
    page_object_code: str,
    test_spec_filename: str,
    test_spec_code: str,
    test_ids: list[str] | None = None,
    timeout_seconds: int = DEFAULT_EXECUTION_TIMEOUT_SECONDS,
) -> SandboxRunOutput:
    """Execute approved Playwright tests inside an isolated `python -I -m pytest` subprocess.

    TODO(Member 2):
    - Create a temporary directory (`tempfile.mkdtemp(prefix="wta_run_")`), write sandbox files,
      and always clean up the directory in a `finally:` block.
    - Launch `[sys.executable, "-I", "-m", "pytest", ...]` with `cwd=workspace_dir`,
      `env=build_sanitized_env(...)`, and `timeout=timeout_seconds`.
    - Measure strictly browser/test execution duration (`execution_duration_ms`).
    - Parse `run_report.json` produced by `conftest.py` and return `SandboxRunOutput`.
    """
    raise NotImplementedError("TODO(Member 2): implement run_isolated_pytest")
