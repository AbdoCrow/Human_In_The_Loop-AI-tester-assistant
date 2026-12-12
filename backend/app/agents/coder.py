"""Coder Agent for Locator-Registry-Bound Playwright Python POM generation, revision, and repair.

Deterministic locator compilation lives in `backend.app.agents.locator_registry` and is
re-exported here so existing imports remain stable.

Owner: Member 1 (Artificial Intelligence, Agents & Validators Lead)
"""

import json
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, Field

from backend.app.agents.locator_registry import (
    SUPPORTED_LOCATOR_KINDS,
    LocatorRegistryError,
    build_verified_locator_registry,
    canonicalize_python_locator,
    extract_locator_strategy,
    render_python_locator,
    suggest_property_name,
)
from backend.app.model_adapter import call_model, fence_untrusted_observations
from backend.app.schemas.artifacts import CodeArtifactPayload
from backend.app.schemas.maintenance import LocatorDiffItem
from backend.app.schemas.model_usage import ModelUsage


PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"


class _AmbiguityClarificationReply(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


def _noop_usage(_usage: ModelUsage) -> None:
    return None


def _validate_safe_artifact_filenames(payload: CodeArtifactPayload) -> None:
    """Reject path traversal or non-Python filenames before code ever reaches disk."""
    for label, filename in (
        ("page_object_filename", payload.page_object_filename),
        ("test_spec_filename", payload.test_spec_filename),
    ):
        cleaned = filename.strip()
        if (
            not cleaned.endswith(".py")
            or "\\" in cleaned
            or cleaned.startswith("/")
            or ".." in Path(cleaned).parts
        ):
            raise ValueError(f"{label} must be a safe relative .py path (got {filename!r}).")


def _extract_selected_element_ids(approved_cases: list[dict[str, object]]) -> list[str] | None:
    ids = [
        item.strip()
        for case in approved_cases
        if isinstance(case.get("element_ids"), list)
        for item in case["element_ids"]
        if isinstance(item, str) and item.strip()
    ]
    return list(dict.fromkeys(ids)) if ids else None


def _fence_registry(
    target_url: str,
    registry: dict[str, dict[str, object]],
    *,
    extra: dict[str, object] | None = None,
) -> dict[str, object]:
    extra_page_data: dict[str, object] = {"verified_locator_registry": registry, **(extra or {})}
    return fence_untrusted_observations(
        url=target_url,
        elements=list(registry.values()),
        extra_page_data=extra_page_data,
    )


def _build_retry_messages(
    prompt_payload: dict[str, object],
    previous_attempt: CodeArtifactPayload | None,
    validation_errors: list[str] | None,
) -> tuple[dict[str, object] | None, list[dict[str, str]] | None]:
    """Use multi-turn chat history when repairing a failed draft from validator errors."""
    if not validation_errors:
        return prompt_payload, None
    if previous_attempt is None:
        return {**prompt_payload, "validation_errors": validation_errors}, None

    history = [
        {"role": "user", "content": json.dumps(prompt_payload, ensure_ascii=False, indent=2)},
        {"role": "assistant", "content": previous_attempt.model_dump_json()},
    ]
    retry_turn = {
        "instruction": "Fix every validation error below and return the corrected CodeArtifactPayload JSON.",
        "validation_errors": validation_errors,
    }
    return retry_turn, history


async def _call_coder(
    *,
    prompt_filename: str,
    prompt_payload: dict[str, object],
    purpose: str,
    previous_attempt: CodeArtifactPayload | None = None,
    validation_errors: list[str] | None = None,
    save_usage: Callable[[ModelUsage], None] | None = None,
) -> CodeArtifactPayload:
    system_prompt = (PROMPTS_DIR / prompt_filename).read_text(encoding="utf-8")
    turn_prompt, history = _build_retry_messages(prompt_payload, previous_attempt, validation_errors)
    reply, _usage = await call_model(
        system_prompt,
        turn_prompt,
        CodeArtifactPayload,
        _validate_safe_artifact_filenames,
        save_usage or _noop_usage,
        agent_role="coder",
        purpose=purpose,
        messages=history,
    )
    return reply


async def generate_pom_code(
    *,
    target_url: str,
    approved_cases: list[dict[str, object]],
    confirmed_rules: list[dict[str, object]],
    frozen_elements: list[dict[str, object]],
    validation_errors: list[str] | None = None,
    previous_attempt: CodeArtifactPayload | None = None,
    save_usage: Callable[[ModelUsage], None] | None = None,
) -> CodeArtifactPayload:
    """Generate a Python Playwright Page Object Model class + pytest spec from approved cases."""
    registry = build_verified_locator_registry(
        frozen_elements,
        selected_ids=_extract_selected_element_ids(approved_cases),
    )
    prompt_payload: dict[str, object] = {
        "target_url": target_url,
        "approved_cases": approved_cases,
        "confirmed_rules": confirmed_rules,
        **_fence_registry(target_url, registry),
    }
    return await _call_coder(
        prompt_filename="coder_pom.txt",
        prompt_payload=prompt_payload,
        purpose="coder_generate",
        previous_attempt=previous_attempt,
        validation_errors=validation_errors,
        save_usage=save_usage,
    )


async def revise_pom_code(
    *,
    current_code: CodeArtifactPayload,
    feedback: str,
    frozen_elements: list[dict[str, object]],
    failure_context: dict[str, object] | None = None,
    target_url: str = "",
    validation_errors: list[str] | None = None,
    previous_attempt: CodeArtifactPayload | None = None,
    save_usage: Callable[[ModelUsage], None] | None = None,
) -> CodeArtifactPayload:
    """Revise existing POM + test spec from tester feedback and/or execution failure logs."""
    bound_ids = list(dict.fromkeys(current_code.element_bindings.values())) or None
    registry = build_verified_locator_registry(frozen_elements, selected_ids=bound_ids)
    extra = {"failure_context": failure_context} if failure_context else None
    prompt_payload: dict[str, object] = {
        "feedback": feedback.strip(),
        "current_code": current_code.model_dump(),
        **_fence_registry(target_url, registry, extra=extra),
    }
    return await _call_coder(
        prompt_filename="coder_revise.txt",
        prompt_payload=prompt_payload,
        purpose="coder_revise",
        previous_attempt=previous_attempt,
        validation_errors=validation_errors,
        save_usage=save_usage,
    )


async def propose_maintenance_repair(
    *,
    current_code: CodeArtifactPayload,
    confirmed_changes: list[LocatorDiffItem],
    rescan_elements: list[dict[str, object]],
    target_url: str = "",
    validation_errors: list[str] | None = None,
    previous_attempt: CodeArtifactPayload | None = None,
    save_usage: Callable[[ModelUsage], None] | None = None,
) -> CodeArtifactPayload:
    """Generate a minimal POM repair patch for verified/tester-confirmed locator changes."""
    if not confirmed_changes:
        raise ValueError("At least one confirmed locator change is required to propose a repair.")

    missing_props = [item.pom_property_name for item in confirmed_changes if item.recommended_candidate is None]
    if missing_props:
        raise ValueError(
            f"Confirmed change(s) missing a recommended replacement candidate: {', '.join(missing_props)}."
        )

    replacement_ids = [item.recommended_candidate.rescan_element_id for item in confirmed_changes if item.recommended_candidate]
    rescan_registry = build_verified_locator_registry(rescan_elements, selected_ids=replacement_ids)
    locator_replacements = [
        {
            "pom_property_name": item.pom_property_name,
            "old_element_id": item.baseline_element_id,
            "old_locator": item.old_locator,
            "affected_test_ids": item.affected_test_ids,
            "new_element_id": item.recommended_candidate.rescan_element_id,
            "new_python_locator": rescan_registry[item.recommended_candidate.rescan_element_id]["python_locator"],
            "evidence_notes": item.recommended_candidate.evidence_notes,
        }
        for item in confirmed_changes
        if item.recommended_candidate is not None
    ]
    prompt_payload: dict[str, object] = {
        "current_code": current_code.model_dump(),
        "locator_replacements": locator_replacements,
        **_fence_registry(target_url, rescan_registry),
    }
    return await _call_coder(
        prompt_filename="maintenance_repair.txt",
        prompt_payload=prompt_payload,
        purpose="maintenance_repair",
        previous_attempt=previous_attempt,
        validation_errors=validation_errors,
        save_usage=save_usage,
    )


async def draft_ambiguity_clarification(
    *,
    ambiguous_items: list[LocatorDiffItem],
    target_url: str = "",
    save_usage: Callable[[ModelUsage], None] | None = None,
) -> str:
    """Ask the tester a concise evidence-backed clarification question for ambiguous/removed locators."""
    if not ambiguous_items:
        raise ValueError("At least one ambiguous or removed locator item is required.")

    system_prompt = (PROMPTS_DIR / "maintenance_clarify.txt").read_text(encoding="utf-8")
    fenced = fence_untrusted_observations(
        url=target_url,
        elements=[],
        extra_page_data={"ambiguous_items": [item.model_dump() for item in ambiguous_items]},
    )
    reply, _usage = await call_model(
        system_prompt,
        fenced,
        _AmbiguityClarificationReply,
        lambda _r: None,
        save_usage or _noop_usage,
        agent_role="planner",
        purpose="maintenance_clarify",
    )
    return reply.question


__all__ = [
    "LocatorRegistryError",
    "PROMPTS_DIR",
    "SUPPORTED_LOCATOR_KINDS",
    "build_verified_locator_registry",
    "canonicalize_python_locator",
    "draft_ambiguity_clarification",
    "extract_locator_strategy",
    "generate_pom_code",
    "propose_maintenance_repair",
    "render_python_locator",
    "revise_pom_code",
    "suggest_property_name",
]
