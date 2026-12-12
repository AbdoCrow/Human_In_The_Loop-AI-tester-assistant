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
    attempt: int
    draft: CodeArtifactPayload | None
    validation: ValidationReport | None
    usages: list[ModelUsage]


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

    if mode == "generate":
        draft = await generate_pom_code(
            approved_cases=state.get("approved_cases", []),
            confirmed_rules=state.get("confirmed_rules", []),
            frozen_elements=state["frozen_elements"],
            **shared,
        )
    elif mode == "revise":
        current = state.get("current_code")
        if current is None:
            raise ValueError("revise mode requires `current_code`.")
        draft = await revise_pom_code(
            current_code=current,
            feedback=state.get("feedback") or "",
            frozen_elements=state["frozen_elements"],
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
            rescan_elements=state["frozen_elements"],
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
    report = validate_generated_code(
        draft,
        state["frozen_elements"],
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
    max_retries = state.get("max_retries", MAX_CODER_RETRIES)
    # 1 initial attempt + up to `max_retries` repair turns = `max_retries + 1` total attempts.
    if state.get("attempt", 0) <= max_retries:
        return "run_coder"
    return END


_builder = StateGraph(CodeGraphState)
_builder.add_node("run_coder", run_coder)
_builder.add_node("validate_code", validate_code)
_builder.add_edge(START, "run_coder")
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
        "max_retries": max(0, max_retries),
        "save_usage": save_usage,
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
    )
