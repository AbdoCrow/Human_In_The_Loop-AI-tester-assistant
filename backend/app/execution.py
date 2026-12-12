"""Backend execution controller bridging FastAPI routes and the isolated Playwright worker.

Owner: Member 2 (Browser Runner, Sandbox & Maintenance Engine Lead)
"""

from backend.app.schemas.artifacts import CodeArtifactPayload
from backend.app.schemas.execution import ExecutionRunDetail


async def execute_approved_code(
    *,
    session_id: str,
    code_version_id: str,
    target_url: str,
    code_payload: CodeArtifactPayload,
    test_ids: list[str] | None = None,
) -> ExecutionRunDetail:
    """Run an already-approved code version via `runner.executor.run_isolated_pytest`.

    TODO(Member 2):
    - Execute `run_isolated_pytest(...)` off the FastAPI event loop via `asyncio.to_thread`.
    - Translate `SandboxRunOutput` into `ExecutionRunDetail` with per-case pass/fail
      statuses, tracebacks, base64 screenshots, `blocked_origins`, and `execution_duration_ms`.
    - Handle timeout / crash states cleanly without crashing the FastAPI backend.
    """
    raise NotImplementedError("TODO(Member 2): implement execute_approved_code")
