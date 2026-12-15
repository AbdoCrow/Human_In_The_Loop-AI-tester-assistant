"""Unified Cloud Run & single-port tunnel entrypoint.

Wraps `backend.app.main:app` untouched so:
- `/healthz` reports liveness for Google Cloud Run probes
- `/demo` serves `demo_site/` (`v1/` and `v2/`) directly in the cloud
- `/` serves the built React app (`frontend/dist`) from the same origin (zero CORS issues)
- When `WTA_CLOUD_CONTAINER=1`, Chromium automatically receives container-safe launch flags.
"""

import os
from pathlib import Path

from fastapi.staticfiles import StaticFiles

from backend.app.main import app


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONTAINER_CHROMIUM_ARGS = (
    "--no-sandbox",
    "--disable-setuid-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
)


def _enable_container_chromium_flags() -> None:
    """Inject container-safe Chromium flags in Cloud Run / Docker without editing runner code."""
    if os.environ.get("WTA_CLOUD_CONTAINER") != "1":
        return

    from playwright.async_api import BrowserType

    if getattr(BrowserType.launch, "_wta_cloud_patched", False):
        return

    original_launch = BrowserType.launch

    async def _launch_with_container_args(self, *args, **kwargs):
        existing = list(kwargs.get("args") or [])
        for flag in CONTAINER_CHROMIUM_ARGS:
            if flag not in existing:
                existing.append(flag)
        kwargs["args"] = existing
        return await original_launch(self, *args, **kwargs)

    _launch_with_container_args._wta_cloud_patched = True  # type: ignore[attr-defined]
    BrowserType.launch = _launch_with_container_args  # type: ignore[method-assign]


_enable_container_chromium_flags()


@app.get("/healthz", tags=["health"])
async def healthz() -> dict[str, str]:
    return {"status": "ok", "mode": "cloudrun"}


_demo_dir = PROJECT_ROOT / "demo_site"
if _demo_dir.is_dir():
    app.mount("/demo", StaticFiles(directory=str(_demo_dir), html=True), name="demo-site")

_frontend_dist = PROJECT_ROOT / "frontend" / "dist"
if _frontend_dist.is_dir():
    app.mount("/", StaticFiles(directory=str(_frontend_dist), html=True), name="frontend-ui")
