from dataclasses import asdict
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from backend.app.agents.tools import ScopedToolDispatcher, ToolContext
from backend.app.model_adapter import call_model, fence_untrusted_observations
from backend.app.persistence import SessionRepository
from backend.app.schemas.workflow import CaseDrafts, Clarification, DesignReply, TestCase, WorkflowRequest


PROMPTS = Path(__file__).with_name("prompts")


class WorkflowConflict(Exception):
    pass


class GraphState(TypedDict):
    action: WorkflowRequest
    session_id: str
    repository: SessionRepository
    context: dict
    workflow: dict


def verify_cases(cases, allowed_ids: set[str]) -> None:
    seen = set()
    for case in cases:
        case_ids = set(case.element_ids)
        if not case_ids.issubset(allowed_ids):
            raise ValueError("A test case references elements outside the verified selection.")
        if len(case.element_ids) != len(case_ids):
            raise ValueError("Element IDs must not be repeated within a case.")
        for step in case.steps:
            if step.element_id is not None:
                if step.element_id not in allowed_ids:
                    raise ValueError("A test step references an element outside the verified selection.")
                if step.element_id not in case_ids:
                    raise ValueError("A test step references an element not listed in its case element_ids.")
        steps = tuple(
            (" ".join(step.action.lower().split()), " ".join(step.expected_result.lower().split()))
            for step in case.steps
        )
        signature = (
            tuple(sorted(case.element_ids)), tuple(case.preconditions),
            tuple(case.test_data), steps, case.final_expected_result,
        )
        if signature in seen:
            raise ValueError("Duplicate test cases were found.")
        seen.add(signature)


def verify_clarification(clarification: Clarification, allowed_ids: set[str]) -> None:
    if not set(clarification.relevant_element_ids).issubset(allowed_ids):
        raise ValueError("Clarification references elements outside the verified selection.")


def build_planner_prompt_payload(context: dict, answers: list[dict]) -> dict[str, object]:
    """Separate trusted testing scope/answers from fenced untrusted webpage observations."""
    fenced = fence_untrusted_observations(
        url=context["url"],
        elements=context["elements"],
    )
    return {
        "inspection_id": context["inspection_id"],
        "testing_goal": context["testing_goal"],
        "clarifications": answers,
        **fenced,
    }


def usage_saver(state: GraphState):
    context = state["context"]

    def save(usage):
        state["repository"].add_model_call(
            state["session_id"], usage, context["inspection_id"],
            [element["element_id"] for element in context["elements"]], "test_cases",
            agent_role="planner",
        )

    return save


async def design_cases(state: GraphState) -> dict:
    context = state["context"]
    previous = state["workflow"]
    clarification = state["action"].additional_requirements
    same_scope = previous.get("context", {}).get("scope_key") == context["scope_key"]
    answers = list(previous.get("answers", [])) if same_scope else []
    if clarification:
        answers.append({"question": previous.get("question"), "answer": clarification})
    if len(answers) > 8:
        raise WorkflowConflict("Add the agreed details to the testing goal and regenerate.")

    selected_ids = tuple(
        str(item["element_id"]) for item in context["elements"] if item.get("element_id")
    )
    dispatcher = ScopedToolDispatcher(
        context=ToolContext(
            session_id=state["session_id"],
            inspection_id=str(context.get("inspection_id", "")),
            url=str(context.get("url", "")),
            captured_at=str(context.get("captured_at", "")),
            frozen_elements=tuple(context["elements"]),
            selected_element_ids=selected_ids,
        ),
        agent_role="planner",
    )
    selected_bundle = dispatcher.call("get_selected_elements")
    dispatcher.call("get_inspection_summary")
    grounded_context = {**context, "elements": selected_bundle["elements"]}
    allowed_ids = {item["element_id"] for item in grounded_context["elements"]}

    def validate(reply):
        if isinstance(reply.root, CaseDrafts):
            verify_cases(reply.root.test_cases, allowed_ids)
        else:
            verify_clarification(reply.root, allowed_ids)

    reply, usage = await call_model(
        (PROMPTS / "test_cases.txt").read_text(encoding="utf-8"),
        build_planner_prompt_payload(grounded_context, answers),
        DesignReply,
        validate,
        usage_saver(state),
        agent_role="planner",
        purpose="planner_design",
    )
    question, cases = None, []
    evidence_summary = None
    clarification_meta = None
    if isinstance(reply.root, CaseDrafts):
        cases = [{**case.model_dump(), "test_id": f"TC-{index:03}"}
                 for index, case in enumerate(reply.root.test_cases, 1)]
        evidence_summary = reply.root.evidence_summary.model_dump()
    else:
        question = reply.root.question
        clarification_meta = {
            "missing_detail_type": reply.root.missing_detail_type,
            "relevant_element_ids": reply.root.relevant_element_ids,
        }
    return {"workflow": {
        "context": context,
        "stage": "clarification" if question else "case_review",
        "question": question,
        "clarification_meta": clarification_meta,
        "evidence_summary": evidence_summary,
        "answers": answers,
        "cases": cases,
        "approved_ids": [],
        "usage": usage.model_dump(),
        "tool_audit_log": [asdict(entry) for entry in dispatcher.audit_log],
        "content": question or f"{len(cases)} test case(s) ready for review.",
    }}


def review_cases(state: GraphState) -> dict:
    workflow = state["workflow"]
    approved = state["action"].approved_cases
    original_ids = {case["test_id"] for case in workflow["cases"]}
    approved_ids = [case.test_id for case in approved]
    if len(set(approved_ids)) != len(approved_ids) or not set(approved_ids).issubset(original_ids):
        raise ValueError("Approve only test IDs from the draft you reviewed.")
    verify_cases(approved, {item["element_id"] for item in workflow["context"]["elements"]})
    edited = {case.test_id: case.model_dump() for case in approved}
    return {"workflow": {
        **workflow,
        "stage": "cases_approved" if approved else "cases_rejected",
        "cases": [edited.get(case["test_id"], case) for case in workflow["cases"]],
        "approved_ids": approved_ids,
        "content": f"{len(approved_ids)} test case(s) approved." if approved else "Test cases rejected.",
    }}


def reopen_cases(state: GraphState) -> dict:
    """Put approved or rejected cases back into review so the tester can edit them again."""
    workflow = state["workflow"]
    if not workflow.get("cases"):
        raise WorkflowConflict("There are no test cases to reopen. Generate them first.")
    return {"workflow": {
        **workflow,
        "stage": "case_review",
        # `approved_ids` is kept so the review starts from the last decision.
        "content": "Test cases reopened for review.",
    }}


def load_plan(state: GraphState) -> dict:
    """Bring a saved test plan version back into review so the tester can edit it again."""
    action = state["action"]
    if not action.plan_version_id:
        raise ValueError("Choose a saved test plan version to load.")
    plan = state["repository"].get_artifact_version_by_id(state["session_id"], action.plan_version_id)
    if plan is None or plan.artifact_type != "test_plan":
        raise ValueError("That test plan version was not found in this session.")
    cases = [TestCase.model_validate(case) for case in plan.content.get("test_cases") or []]
    if not cases:
        raise ValueError(f"Test plan v{plan.version_number} has no test cases.")

    context = state["context"]
    allowed_ids = {item["element_id"] for item in context["elements"]}
    missing = sorted({element_id for case in cases for element_id in case.element_ids} - allowed_ids)
    if missing:
        raise WorkflowConflict(
            f"Test plan v{plan.version_number} uses elements that are not selected now: "
            f"{', '.join(missing)}. Select them on the Inspect page (inspect the same page "
            "again if needed), then load the plan again."
        )
    verify_cases(cases, allowed_ids)

    evidence = plan.content.get("evidence_summary") or {}
    return {"workflow": {
        "context": context,
        "stage": "case_review",
        "question": None,
        "clarification_meta": None,
        "evidence_summary": evidence,
        "answers": [],
        "cases": [case.model_dump() for case in cases],
        # All cases start approved, as they were in the saved plan.
        "approved_ids": [case.test_id for case in cases],
        "loaded_plan_version_id": plan.version_id,
        "content": f"Loaded test plan v{plan.version_number} for editing.",
    }}


ACTIONS = {
    "design": ("design_cases", None),
    "clarify": ("design_cases", ("clarification",)),
    "approve_cases": ("review_cases", ("case_review",)),
    "reopen_cases": ("reopen_cases", ("cases_approved", "cases_rejected")),
    "load_plan": ("load_plan", None),
}


def next_node(state: GraphState) -> str:
    action = state["action"]
    workflow = state["workflow"]
    node, required_stages = ACTIONS[action.action]
    revision = workflow.get("revision")
    if (required_stages or action.revision is not None) and action.revision != revision:
        raise WorkflowConflict("This draft has changed. Reload it before continuing.")
    if required_stages:
        if workflow.get("stage") not in required_stages:
            raise WorkflowConflict("Complete the current review step before continuing.")
        if workflow["context"]["scope_key"] != state["context"]["scope_key"]:
            raise WorkflowConflict("The testing scope changed. Regenerate the cases for the new scope.")
    if action.action == "clarify" and not action.additional_requirements:
        raise ValueError("Enter an answer to the clarification question.")
    return node


builder = StateGraph(GraphState)
for step in (design_cases, review_cases, reopen_cases, load_plan):
    builder.add_node(step.__name__, step)
    builder.add_edge(step.__name__, END)
builder.add_conditional_edges(START, next_node, {node: node for node, _ in ACTIONS.values()})
assistant_graph = builder.compile()

# Phase 2 multi-agent Coder -> Validator LangGraph (re-exported for route/service callers).
from backend.app.agents.code_graph import code_generation_graph, run_code_workflow  # noqa: E402, F401
