"""Isolated Playwright test execution worker (restricted child subprocess).

Owner: Member 2 (Browser Runner, Sandbox & Maintenance Engine Lead)
"""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from runner.conftest_template import CONFTEST_TEMPLATE


DEFAULT_EXECUTION_TIMEOUT_SECONDS = 90

# Only these OS-runtime variables survive into the sandbox; everything else
# (model URLs, database paths, API keys, secrets, tokens) is dropped.
_ENV_ALLOWLIST = frozenset({
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "TEMP",
    "TMP",
    "TMPDIR",
    "LOCALAPPDATA",
    "APPDATA",
    "USERPROFILE",
    "HOME",
    "PATH",
    "LANG",
    "LC_ALL",
    "DISPLAY",
    "XAUTHORITY",
    "PLAYWRIGHT_BROWSERS_PATH",
    "WTA_CLOUD_CONTAINER",
})

# Defensive denylist applied even to allowlisted names.
_ENV_DENY_PATTERN = re.compile(r"API_KEY|SECRET|TOKEN|PASSWORD|OLLAMA|DATABASE", re.IGNORECASE)

_TEST_ID_TOKEN = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class SandboxRunOutput:
    exit_code: int
    timed_out: bool
    execution_duration_ms: float
    stdout: str
    stderr: str
    report: dict[str, object] | None


def _target_origin(target_url: str) -> str:
    parts = urlsplit(target_url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("Execution target must be a complete HTTP or HTTPS URL.")
    return f"{parts.scheme}://{parts.netloc}"


def build_sanitized_env(target_origin: str, report_path: Path) -> dict[str, str]:
    """Build a minimal environment stripped of API keys, DB paths, model URLs, and secrets."""
    env = {
        name: value
        for name, value in os.environ.items()
        if name.upper() in _ENV_ALLOWLIST and not _ENV_DENY_PATTERN.search(name)
    }
    env["WTA_ALLOWED_ORIGIN"] = target_origin
    env["WTA_REPORT_PATH"] = str(report_path)
    for passthrough in ("WTA_SLOW_MO", "WTA_TEST_TIMEOUT_MS"):
        if passthrough in os.environ:
            env[passthrough] = os.environ[passthrough]
    return env


def _validate_sandbox_filename(filename: str, label: str) -> str:
    cleaned = filename.strip().replace("\\", "/")
    if not cleaned or not cleaned.endswith(".py"):
        raise ValueError(f"{label} must be a relative .py path.")
    if ":" in cleaned:
        raise ValueError(f"{label} must not contain a drive or scheme.")
    pure = PurePosixPath(cleaned)
    if pure.is_absolute() or any(part == ".." for part in pure.parts):
        raise ValueError(f"{label} must not contain absolute or parent-directory paths.")
    if pure.name == "conftest.py":
        raise ValueError(f"{label} must not overwrite the controlled conftest.py.")
    return cleaned


def write_sandbox_workspace(
    workspace_dir: Path,
    *,
    page_object_filename: str,
    page_object_code: str,
    test_spec_filename: str,
    test_spec_code: str,
) -> str:
    """Write the controlled conftest, Page Object, and test spec into an ephemeral folder.

    Returns the relative test spec path to hand to pytest. The POM and spec are written
    read-only so an executing test cannot rewrite its own grounded code.
    """
    pom_rel = _validate_sandbox_filename(page_object_filename, "page_object_filename")
    spec_rel = _validate_sandbox_filename(test_spec_filename, "test_spec_filename")

    # The controlled conftest sits at the workspace root; in pytest's default import
    # mode this also places the root on sys.path so `from pages... import ...` resolves.
    (workspace_dir / "conftest.py").write_text(CONFTEST_TEMPLATE, encoding="utf-8")

    generated: list[Path] = []
    for rel, code in ((pom_rel, page_object_code), (spec_rel, test_spec_code)):
        path = workspace_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        # Make intermediate package dirs importable (e.g. `from pages.login_page import ...`).
        parent = path.parent
        while parent != workspace_dir and parent != parent.parent:
            init_file = parent / "__init__.py"
            if not init_file.exists():
                init_file.write_text("", encoding="utf-8")
            parent = parent.parent
        path.write_text(code, encoding="utf-8")
        generated.append(path)

    for path in generated:
        path.chmod(stat.S_IREAD)

    return spec_rel


def _k_expression(test_ids: list[str] | None) -> str | None:
    tokens = []
    for test_id in test_ids or []:
        token = _TEST_ID_TOKEN.sub("_", test_id.strip().lower()).strip("_")
        if token:
            tokens.append(token)
    unique = list(dict.fromkeys(tokens))
    return " or ".join(unique) if unique else None


def _on_rm_error(func, path, _exc):
    # Read-only generated files resist deletion on Windows; clear the bit and retry.
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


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
    """Execute approved Playwright tests inside an isolated `python -E -P -X utf8 -m pytest` subprocess."""
    origin = _target_origin(target_url)
    workspace_dir = Path(tempfile.mkdtemp(prefix="wta_run_"))
    report_path = workspace_dir / "run_report.json"

    try:
        spec_rel = write_sandbox_workspace(
            workspace_dir,
            page_object_filename=page_object_filename,
            page_object_code=page_object_code,
            test_spec_filename=test_spec_filename,
            test_spec_code=test_spec_code,
        )
        # -E ignores PYTHON* env vars, -P omits CWD from sys.path, and -X utf8 avoids
        # Windows cp1252 failures on Playwright's Unicode assertion logs, while still
        # allowing user site-packages so pytest/playwright load outside a virtualenv.
        command = [
            sys.executable,
            "-E",
            "-P",
            "-X",
            "utf8",
            "-m",
            "pytest",
            spec_rel,
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
        ]
        k_expr = _k_expression(test_ids)
        if k_expr:
            command.extend(["-k", k_expr])

        env = build_sanitized_env(origin, report_path)

        timed_out = False
        started = time.perf_counter()
        try:
            completed = subprocess.run(
                command,
                cwd=str(workspace_dir),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_seconds,
            )
            exit_code = completed.returncode
            stdout, stderr = completed.stdout or "", completed.stderr or ""
        except subprocess.TimeoutExpired as expired:
            timed_out = True
            exit_code = -1
            stdout = expired.stdout or ""
            stderr = expired.stderr or ""
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", "replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", "replace")
            stderr += f"\nExecution exceeded {timeout_seconds}s and was terminated."
        execution_duration_ms = (time.perf_counter() - started) * 1000

        report: dict[str, object] | None = None
        if report_path.exists():
            try:
                report = json.loads(report_path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                report = None

        return SandboxRunOutput(
            exit_code=exit_code,
            timed_out=timed_out,
            execution_duration_ms=round(execution_duration_ms, 3),
            stdout=stdout,
            stderr=stderr,
            report=report,
        )
    finally:
        shutil.rmtree(workspace_dir, onerror=_on_rm_error)
