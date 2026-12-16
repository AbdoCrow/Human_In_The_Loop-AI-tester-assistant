import asyncio
import json
from backend.app.routes.common import session_lock
from fastapi import APIRouter, HTTPException, Request

from backend.app.model_adapter import ModelOutputError, OllamaError
from backend.app.routes.sessions import require_session
from backend.app.schemas.workflow import WorkflowRequest
from backend.app.workflow import WorkflowConflict, assistant_graph
from backend.app.persistence import SessionRepository
from backend.app.versioning import build_test_plan_content, render_canonical_text


router = APIRouter()


def public_workflow(workflow: dict) -> dict:
    review = {key: workflow[key] for key in ("stage", "revision", "inspection_id", "cases", "approved_ids")}
    if review["stage"] not in ("clarification", "case_review", "cases_approved", "cases_rejected"):
        review["stage"] = "cases_approved" if review["approved_ids"] else "cases_rejected"
    review["plan_version_id"] = workflow.get("plan_version_id")
    review["testing_goal"] = (workflow.get("context") or {}).get("testing_goal")
    for field in ("evidence_summary", "clarification_meta", "tool_audit_log"):
        if field in workflow:
            review[field] = workflow[field]
    return review



def plan_source_action(stored: dict, payload: WorkflowRequest) -> str:
    """`human_edit` if the tester changed any case while approving, else `ai_generated`."""
    drafted = {case["test_id"]: case for case in stored.get("cases") or []}
    for case in payload.approved_cases:
        approved = case.model_dump()
        original = drafted.get(case.test_id) or {}
        if approved != {key: original.get(key) for key in approved}:
            return "human_edit"
    return "ai_generated"


def version_approved_plan(
    repository: SessionRepository,
    session_id: str,
    inspection_id: str,
    workflow: dict,
    source_action: str,
) -> str:
    """Freeze evidence and save the approved cases as an immutable, approved test plan."""
    content = build_test_plan_content(workflow)
    snapshot = repository.freeze_snapshot(session_id, inspection_id)
    # Same goal on the same page -> next plan version of that suite;
    # a new goal starts its own suite with its own numbering and history.
    suite = repository.get_or_create_test_suite(
        session_id, url=content.get("url"), testing_goal=content.get("testing_goal"),
    )
    head = repository.get_head_artifact_version(session_id, "test_plan", suite.suite_id)
    version = repository.create_artifact_version(
        session_id,
        suite_id=suite.suite_id,
        artifact_type="test_plan",
        inspection_id=inspection_id,
        snapshot_id=snapshot.snapshot_id,
        source_action=source_action,
        content=content,
        canonical_text=render_canonical_text("test_plan", content),
        # The tester's approval of the cases *is* this version's approval.
        approval_status="approved",
        parent_version_id=head.version_id if head else None,
    )
    return version.version_id


def switch_to_plan_scope(repository: SessionRepository, session, plan_version_id: str | None):
    """Point the session at a saved plan's page, elements and goal so it can be edited there."""
    if not plan_version_id:
        raise HTTPException(422, detail="Choose a saved test plan version to load.")
    plan = repository.get_artifact_version_by_id(session.session_id, plan_version_id)
    if plan is None or plan.artifact_type != "test_plan":
        raise HTTPException(422, detail="That test plan version was not found in this session.")

    url = plan.content.get("url")
    # Its own inspection if still there, else the newest inspection of the same page.
    inspection = next(
        (item for item in session.inspections if item.inspection_id == plan.inspection_id), None,
    ) or next((item for item in reversed(session.inspections) if item.url == url), None)
    if inspection is None:
        raise HTTPException(409, detail=(
            f"The page of test plan v{plan.version_number} ({url}) is no longer in this session. "
            "Inspect it again, then load the plan."
        ))

    element_ids = [str(item) for item in plan.content.get("element_ids") or []]
    available = {element.element_id for element in inspection.elements}
    missing = [element_id for element_id in element_ids if element_id not in available]
    if missing:
        raise HTTPException(409, detail=(
            f"Elements {', '.join(missing)} of test plan v{plan.version_number} are not on the "
            f"inspected page {url} any more. Inspect it again, then load the plan."
        ))

    repository.update_session_state(
        session.session_id, inspection.inspection_id, element_ids,
        plan.content.get("testing_goal") or session.testing_goal,
    )
    return repository.get_session(session.session_id)


def selected_context(session, inspection) -> dict:
    elements = {element.element_id: element for element in inspection.elements}
    selected = []
    unavailable = []
    for element_id in session.selected_element_ids:
        element = elements.get(element_id)
        if not element:
            unavailable.append(element_id)
            continue
        locator = getattr(element, "locator_strategy", None)
        css = getattr(element, "reusable_locator", None)
        if not locator and isinstance(css, str) and css.strip() and not css.startswith("<Locator "):
            locator = {"kind": "css", "selector": css}
        if not locator or element.match_count != 1:
            unavailable.append(element.label)
            continue
        selected.append({
            "element_id": element_id, "label": element.label, "role": element.role,
            "locator": locator, "match_count": element.match_count,
            "observed_in_previous_view": getattr(element, "observed_in_previous_view", False),
        })
    if unavailable:
        raise HTTPException(422, detail={
            "error": "INVALID_LOCATORS",
            "message": "Reinspect the page or select elements with verified reusable locators.",
            "affected_elements": unavailable,
        })
    return {
        "inspection_id": inspection.inspection_id,
        "url": inspection.url,
        "testing_goal": session.testing_goal,
        "elements": selected,
        "scope_key": json.dumps([inspection.url, session.testing_goal, sorted(session.selected_element_ids)]),
    }


@router.get("/sessions/{session_id}/assistant")
async def get_workflow(session_id: str, inspection_id: str, request: Request):
    session = require_session(request, session_id)
    if not any(item.inspection_id == inspection_id for item in session.inspections):
        raise HTTPException(404, detail="Inspection not found in this session.")
    stored = request.app.state.repository.get_workflow(session_id, inspection_id)
    return public_workflow(stored) if stored else None


@router.post("/sessions/{session_id}/assistant")
async def update_workflow(session_id: str, payload: WorkflowRequest, request: Request):
    lock = session_lock(session_id)
    async with lock:
        session = require_session(request, session_id)
        if payload.action == "load_plan":
            session = switch_to_plan_scope(
                request.app.state.repository, session, payload.plan_version_id,
            )
        inspection = next(
            (item for item in session.inspections if item.inspection_id == session.inspection_id),
            None,
        )
        if not inspection:
            raise HTTPException(400, detail="Select an inspection first.")
        if not session.selected_element_ids or not session.testing_goal:
            if payload.action != "design":
                raise HTTPException(409, detail="Set the testing goal and select elements first.")
            return {
                "status": "CLARIFICATION_REQUIRED", "workflow": None,
                "content": ("Which page elements do you want to test?" if not session.selected_element_ids
                            else "What functionality or behavior should be tested?"),
                "validation_errors": [],
            }
        repository = request.app.state.repository
        context = selected_context(session, inspection)
        stored = repository.get_workflow(session_id, inspection.inspection_id) or {}
        try:
            result = await assistant_graph.ainvoke({
                "action": payload, "session_id": session_id, "repository": repository,
                "context": context, "workflow": stored,
            })
        except WorkflowConflict as error:
            raise HTTPException(409, detail=str(error)) from error
        except ModelOutputError as error:
            raise HTTPException(502, detail=str(error)) from error
        except OllamaError as error:
            raise HTTPException(503, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(422, detail=str(error)) from error

        workflow = result["workflow"]
        workflow["revision"] = stored.get("revision", 0) + 1
        workflow["inspection_id"] = inspection.inspection_id
        if payload.action == "approve_cases" and workflow["stage"] == "cases_approved":
            # Version first: if this fails the workflow stays in case_review and can be retried.
            workflow["plan_version_id"] = version_approved_plan(
                repository,
                session_id,
                inspection.inspection_id,
                workflow,
                plan_source_action(stored, payload),
            )
        repository.save_workflow(session_id, inspection.inspection_id, workflow)
        stage = workflow["stage"]
        usage = workflow.get("usage") or {}
        if payload.action in ("design", "clarify"):
            common = {"inspection_id": inspection.inspection_id,
                      "selected_element_ids": session.selected_element_ids}
            repository.add_message(session_id, {
                **common, "role": "user", "text": payload.additional_requirements or session.testing_goal,
            })
            repository.add_message(session_id, {
                **common, "role": "assistant", "text": workflow["content"],
                "needs_clarification": stage == "clarification", "usage": usage,
            })
        status = {"clarification": "CLARIFICATION_REQUIRED", "case_review": "TEST_CASES_READY"}.get(
            stage, "WORKFLOW_UPDATED",
        )
        return {
            "status": status, "content": workflow["content"], "workflow": public_workflow(workflow),
            "plan_version_id": workflow.get("plan_version_id"),
            "model": usage.get("model"), "input_tokens": usage.get("prompt_tokens"),
            "output_tokens": usage.get("completion_tokens"), "total_tokens": usage.get("total_tokens"),
            "response_time_seconds": usage["response_time_ms"] / 1000 if usage else None,
            "validation_errors": [],
        }
