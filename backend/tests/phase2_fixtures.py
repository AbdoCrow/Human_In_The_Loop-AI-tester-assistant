"""Shared builders for Phase 2 storage and API tests. Not a test module."""

import tempfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from backend.app.persistence import SessionRepository
from backend.app.schemas.artifacts import ArtifactVersionDetail, ValidationReport
from backend.app.schemas.inspection import InspectionResponse
from backend.app.versioning import render_canonical_text


CODE = {
    "page_object_filename": "login_page.py",
    "page_object_code": "class LoginPage:\n    def __init__(self, page):\n        self.page = page\n",
    "test_spec_filename": "test_login.py",
    "test_spec_code": "def test_login(page):\n    pass\n",
    "element_bindings": {"login_button": "E1"},
}

PLAN = {
    "url": "http://127.0.0.1:8000/v1",
    "testing_goal": "Login works",
    "element_ids": ["E1"],
    "evidence_summary": {
        "observed_facts": ["Login button is visible"],
        "confirmed_business_rules": [],
        "explicit_assumptions": [],
    },
    "test_cases": [{
        "test_id": "TC-001", "title": "Valid login", "type": "Positive", "priority": "High",
        "objective": "Log in", "element_ids": ["E1"], "preconditions": [], "test_data": [],
        "steps": [{"action": "Click Login", "expected_result": "Dashboard", "element_id": "E1"}],
        "final_expected_result": "Dashboard visible",
    }],
}


def make_inspection(
    inspection_id: str = "i1",
    url: str = "http://127.0.0.1:8000/v1",
    scroll_y: float = 0.0,
    elements: list[dict] | None = None,
) -> InspectionResponse:
    return InspectionResponse(
        inspection_id=inspection_id,
        url=url,
        inspected_at=datetime.now(timezone.utc),
        elements=elements or [{
            "element_id": "E1",
            "label": "button Login",
            "role": "button",
            "locator": "get_by_role('button', name='Login')",
            "locator_strategy": {"kind": "role", "role": "button", "name": "Login"},
            "match_count": 1,
        }],
        preview={
            "image_base64": "abc", "viewport_width": 10, "viewport_height": 10,
            "scroll_x": 0, "scroll_y": scroll_y, "page_width": 10, "page_height": 100,
        },
    )


def validation(passed: bool = True) -> ValidationReport:
    return ValidationReport(
        passed=passed,
        syntax_ok=True,
        security_ok=passed,
        pom_structure_ok=True,
        locators_verified=True,
        errors=[] if passed else ["Layer 2: forbidden import 'os'."],
    )


class Phase2Env:
    """Temporary SQLite repository + a minimal FastAPI app with only the given routers.

    No lifespan runs, so no Playwright browser is started.
    """

    def __init__(self, *routers: APIRouter):
        self.folder = tempfile.TemporaryDirectory()
        self.repo = SessionRepository(Path(self.folder.name) / "test.db")
        self.app = FastAPI()
        for router in routers:
            self.app.include_router(router)
        self.app.state.repository = self.repo
        self.client = TestClient(self.app)
        self.inspections: dict[str, str] = {}
        self.snapshots: dict[str, str] = {}

    def close(self) -> None:
        self.client.close()
        self.repo.close()
        self.folder.cleanup()

    def seed_session(
        self,
        session_id: str = "s1",
        inspection_id: str | None = None,
        elements: list[dict] | None = None,
    ) -> None:
        inspection_id = inspection_id or f"i-{session_id}"
        self.repo.create_session(session_id)
        self.repo.add_inspection(session_id, make_inspection(inspection_id, elements=elements))
        self.repo.update_session_state(session_id, inspection_id, ["E1"], "Login works")
        self.inspections[session_id] = inspection_id
        self.snapshots[session_id] = self.repo.freeze_snapshot(session_id, inspection_id).snapshot_id

    def save_version(
        self,
        session_id: str = "s1",
        artifact_type: str = "playwright_code",
        content: dict | None = None,
        passed: bool = True,
        **kwargs,
    ) -> ArtifactVersionDetail:
        if content is None:
            content = CODE if artifact_type == "playwright_code" else PLAN
        defaults = {
            "source_action": "ai_generated",
            "validation": validation(passed) if artifact_type == "playwright_code" else None,
        }
        return self.repo.create_artifact_version(
            session_id,
            artifact_type=artifact_type,
            inspection_id=self.inspections[session_id],
            snapshot_id=self.snapshots[session_id],
            content=content,
            canonical_text=render_canonical_text(artifact_type, content),
            **{**defaults, **kwargs},
        )

    def approve(self, session_id: str, version: ArtifactVersionDetail) -> ArtifactVersionDetail:
        return self.repo.decide_artifact_version(session_id, version.version_id, "approve")