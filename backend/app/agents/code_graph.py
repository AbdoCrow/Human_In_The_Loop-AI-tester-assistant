"""LangGraph Coder -> Validator bounded self-correction workflow.

Handles initial POM generation (`generate`), tester feedback revision (`revise`),
and maintenance locator repair (`repair`) through one reusable state graph with
transparent per-attempt usage recording and a strict retry cap (`MAX_CODER_RETRIES = 2`).

Owner: Member 1 (Artificial Intelligence, Agents & Validators Lead)
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from backend.app.agents.coder import (
    generate_pom_code,
    propose_maintenance_repair,
    revise_pom_code,
)
from backend.app.agents.locator_registry import LocatorRegistryError
from backend.app.agents.tools import ScopedToolDispatcher, ToolAuditEntry, ToolContext
from backend.app.schemas.artifacts import CodeArtifactPayload, ValidationReport
from backend.app.schemas.maintenance import LocatorDiffItem
from backend.app.schemas.model_usage import ModelUsage
from backend.app.validators.code_validator import validate_generated_code


CoderMode = Literal["generate", "revise", "repair"]
MAX_CODER_RETRIES = 2


@dataclass(frozen=True)
class CodeWorkflowResult:
    """Final output handed to Human Review Gate 2 (or Maintenance Gate 3)."""

    artifact: CodeArtifactPayload
    validation: ValidationReport
    attempts: int
    usages: list[ModelUsage]
    tool_audit_log: tuple[ToolAuditEntry, ...] = ()


class CodeGraphState(TypedDict, total=False):
    mode: CoderMode
    target_url: str
    frozen_elements: list[dict[str, object]]
    expected_test_ids: list[str]
    approved_cases: list[dict[str, object]]
    confirmed_rules: list[dict[str, object]]
    current_code: CodeArtifactPayload | None
    feedback: str | None
    failure_context: dict[str, object] | None
    confirmed_changes: list[LocatorDiffItem]
    max_retries: int
    save_usage: Callable[[ModelUsage], None] | None
    session_id: str
    inspection_id: str
    tool_context: ToolContext | None
    scoped_elements: list[dict[str, object]]
    tool_audit_log: list[ToolAuditEntry]
    attempt: int
    draft: CodeArtifactPayload | None
    validation: ValidationReport | None
    usages: list[ModelUsage]


def _resolve_selected_ids_for_tools(state: CodeGraphState) -> tuple[str, ...]:
    mode = state["mode"]
    available = {
        str(el["element_id"])
        for el in state["frozen_elements"]
        if isinstance(el, dict) and el.get("element_id")
    }
    ids: list[str] = []
    if mode == "generate":
        for case in state.get("approved_cases", []):
            if isinstance(case.get("element_ids"), list):
                ids.extend(str(eid).strip() for eid in case["element_ids"] if str(eid).strip() in available)
    elif mode == "revise" and state.get("current_code") is not None:
        ids.extend(eid for eid in state["current_code"].element_bindings.values() if eid in available)
    elif mode == "repair":
        # Include confirmed replacement IDs plus unique rescan elements so unchanged POM bindings stay grounded.
        for item in state.get("confirmed_changes", []):
            if item.recommended_candidate and item.recommended_candidate.rescan_element_id in available:
                ids.append(item.recommended_candidate.rescan_element_id)
        for el in state["frozen_elements"]:
            if (
                isinstance(el, dict)
                and el.get("element_id")
                and not isinstance(el.get("match_count"), bool)
                and el.get("match_count") == 1
            ):
                ids.append(str(el["element_id"]))

    if not ids:
        ids = [
            str(el["element_id"])
            for el in state["frozen_elements"]
            if isinstance(el, dict)
            and el.get("element_id")
            and not isinstance(el.get("match_count"), bool)
            and el.get("match_count") == 1
        ]
    return tuple(dict.fromkeys(ids))


def load_evidence(state: CodeGraphState) -> dict[str, object]:
    """Load server-scoped read-only evidence through `ScopedToolDispatcher` before calling Coder."""
    ctx = state.get("tool_context")
    if ctx is None:
        ctx = ToolContext(
            session_id=state.get("session_id") or "workflow",
            inspection_id=state.get("inspection_id") or "",
            url=state["target_url"],
            captured_at="",
            frozen_elements=tuple(state["frozen_elements"]),
            selected_element_ids=_resolve_selected_ids_for_tools(state),
            latest_execution_result=state.get("failure_context"),
        )

    dispatcher = ScopedToolDispatcher(context=ctx, agent_role="coder")
    selected_bundle = dispatcher.call("get_selected_elements")
    scoped_elements = list(selected_bundle["elements"])
    if ctx.selected_element_ids:
        try:
            dispatcher.call("get_verified_locator_map")
        except LocatorRegistryError:
            pass

    updates: dict[str, object] = {
        "scoped_elements": scoped_elements,
        "tool_audit_log": list(dispatcher.audit_log),
    }
    if state["mode"] == "revise":
        latest = dispatcher.call("get_latest_execution_result")
        updates["tool_audit_log"] = list(dispatcher.audit_log)
        if state.get("failure_context") is None and latest.get("status") == "ok":
            updates["failure_context"] = latest.get("execution")
    return updates


async def run_coder(state: CodeGraphState) -> dict[str, object]:
    """Invoke the Coder Agent for generate/revise/repair, passing prior validator errors on retries."""
    mode = state["mode"]
    attempt = state.get("attempt", 0) + 1
    prior_validation = state.get("validation")
    prior_errors = prior_validation.errors if prior_validation and not prior_validation.passed else None
    prior_draft = state.get("draft") if prior_errors else None

    usages = list(state.get("usages", []))
    external_saver = state.get("save_usage")

    def record_usage(usage: ModelUsage) -> None:
        usages.append(usage)
        if external_saver is not None:
            external_saver(usage)

    shared = {
        "target_url": state["target_url"],
        "validation_errors": prior_errors,
        "previous_attempt": prior_draft,
        "save_usage": record_usage,
    }

    scoped_elements = (
        state["scoped_elements"]
        if "scoped_elements" in state
        else state["frozen_elements"]
    )

    if mode == "generate":
        draft = await generate_pom_code(
            approved_cases=state.get("approved_cases", []),
            confirmed_rules=state.get("confirmed_rules", []),
            frozen_elements=scoped_elements,
            **shared,
        )
    elif mode == "revise":
        current = state.get("current_code")
        if current is None:
            raise ValueError("revise mode requires `current_code`.")
        draft = await revise_pom_code(
            current_code=current,
            feedback=state.get("feedback") or "",
            frozen_elements=scoped_elements,
            failure_context=state.get("failure_context"),
            **shared,
        )
    elif mode == "repair":
        current = state.get("current_code")
        if current is None:
            raise ValueError("repair mode requires `current_code`.")
        draft = await propose_maintenance_repair(
            current_code=current,
            confirmed_changes=state.get("confirmed_changes", []),
            rescan_elements=scoped_elements,
            **shared,
        )
    else:
        raise ValueError(f"Unsupported coder workflow mode: {mode!r}.")

    return {"attempt": attempt, "draft": draft, "usages": usages}


def validate_code(state: CodeGraphState) -> dict[str, object]:
    """Run all 4 static/locator validation layers plus Assertion Integrity Audit."""
    draft = state.get("draft")
    if draft is None:
        raise ValueError("No generated code draft available to validate.")

    mode = state["mode"]
    scoped_elements = (
        state["scoped_elements"]
        if "scoped_elements" in state
        else state["frozen_elements"]
    )
    report = validate_generated_code(
        draft,
        scoped_elements,
        state.get("expected_test_ids", []),
        previous_code=state.get("current_code"),
        strict_assertions=(mode == "repair"),
    )
    return {"validation": report}


def route_after_validation(state: CodeGraphState) -> str:
    """Retry up to `max_retries` times on validation errors; otherwise hand off to human review."""
    report = state.get("validation")
    if report is not None and report.passed:
        return END
    max_retries = min(MAX_CODER_RETRIES, max(0, state.get("max_retries", MAX_CODER_RETRIES)))
    # 1 initial attempt + up to `max_retries` repair turns = `max_retries + 1` total attempts.
    if state.get("attempt", 0) <= max_retries:
        return "run_coder"
    return END


_builder = StateGraph(CodeGraphState)
_builder.add_node("load_evidence", load_evidence)
_builder.add_node("run_coder", run_coder)
_builder.add_node("validate_code", validate_code)
_builder.add_edge(START, "load_evidence")
_builder.add_edge("load_evidence", "run_coder")
_builder.add_edge("run_coder", "validate_code")
_builder.add_conditional_edges(
    "validate_code",
    route_after_validation,
    {"run_coder": "run_coder", END: END},
)
code_generation_graph = _builder.compile()


async def run_code_workflow(
    *,
    mode: CoderMode,
    target_url: str,
    frozen_elements: list[dict[str, object]],
    expected_test_ids: list[str],
    approved_cases: list[dict[str, object]] | None = None,
    confirmed_rules: list[dict[str, object]] | None = None,
    current_code: CodeArtifactPayload | None = None,
    feedback: str | None = None,
    failure_context: dict[str, object] | None = None,
    confirmed_changes: list[LocatorDiffItem] | None = None,
    max_retries: int = MAX_CODER_RETRIES,
    save_usage: Callable[[ModelUsage], None] | None = None,
    session_id: str = "",
    inspection_id: str = "",
    tool_context: ToolContext | None = None,
) -> CodeWorkflowResult:
    """Execute the bounded Coder -> Validator LangGraph and return a structured result."""
    final_state = await code_generation_graph.ainvoke({
        "mode": mode,
        "target_url": target_url,
        "frozen_elements": frozen_elements,
        "expected_test_ids": expected_test_ids,
        "approved_cases": approved_cases or [],
        "confirmed_rules": confirmed_rules or [],
        "current_code": current_code,
        "feedback": feedback,
        "failure_context": failure_context,
        "confirmed_changes": confirmed_changes or [],
        "max_retries": min(MAX_CODER_RETRIES, max(0, max_retries)),
        "save_usage": save_usage,
        "session_id": session_id,
        "inspection_id": inspection_id,
        "tool_context": tool_context,
        "tool_audit_log": [],
        "attempt": 0,
        "draft": None,
        "validation": None,
        "usages": [],
    })
    return CodeWorkflowResult(
        artifact=final_state["draft"],
        validation=final_state["validation"],
        attempts=final_state["attempt"],
        usages=final_state["usages"],
        tool_audit_log=tuple(final_state.get("tool_audit_log", [])),
    )
