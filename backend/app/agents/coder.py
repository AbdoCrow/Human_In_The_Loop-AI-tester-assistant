"""Coder Agent for Locator-Registry-Bound Playwright Python POM generation, revision, and repair.

Owner: Member 1 (Artificial Intelligence, Agents & Validators Lead)
"""

import ast
import json
import keyword
import re
from pathlib import Path

from backend.app.schemas.artifacts import CodeArtifactPayload
from backend.app.schemas.maintenance import LocatorDiffItem


PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"
SUPPORTED_LOCATOR_KINDS = frozenset({"testid", "role", "label", "placeholder", "text", "css"})


class LocatorRegistryError(ValueError):
    """Raised when inspected elements cannot be compiled into verified unique locators."""


def _py_str(value: str) -> str:
    """Serialize any string into a safe double-quoted Python string literal."""
    return json.dumps(value, ensure_ascii=False)


def _nonempty_str(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def extract_locator_strategy(element: dict[str, object]) -> dict[str, object] | None:
    """Return a normalized `locator_strategy` dict from an observed element record.

    Supports both structured Phase 2 strategies (`testid`, `role`, `label`, `placeholder`,
    `text`, `css`) and Phase 1's legacy `reusable_locator` CSS string fallback.
    """
    raw_strategy = element.get("locator_strategy")
    if isinstance(raw_strategy, dict):
        kind = _nonempty_str(raw_strategy.get("kind"))
        if kind:
            return {**raw_strategy, "kind": kind.lower()}

    reusable = _nonempty_str(element.get("reusable_locator"))
    if reusable and not reusable.startswith("<Locator "):
        return {"kind": "css", "selector": reusable}

    return None


def render_python_locator(strategy: dict[str, object]) -> str:
    """Compile a verified `locator_strategy` dict into an exact Python Playwright expression.

    All dynamic strings are serialized via `_py_str()` so quotes, newlines, or
    prompt-injection payloads inside scraped webpage attributes remain inert string literals.
    """
    kind = _nonempty_str(strategy.get("kind"))
    if not kind:
        raise LocatorRegistryError("Locator strategy is missing a valid 'kind'.")
    kind = kind.lower()

    if kind not in SUPPORTED_LOCATOR_KINDS:
        raise LocatorRegistryError(f"Unsupported locator strategy kind: {kind!r}.")

    if kind == "testid":
        value = _nonempty_str(strategy.get("value") or strategy.get("test_id") or strategy.get("selector"))
        if not value:
            raise LocatorRegistryError("testid locator strategy requires a non-empty 'value'.")
        return f"self.page.get_by_test_id({_py_str(value)})"

    if kind == "role":
        role = _nonempty_str(strategy.get("role"))
        if not role:
            raise LocatorRegistryError("role locator strategy requires a non-empty 'role'.")
        name = strategy.get("name")
        if isinstance(name, str) and name != "":
            exact = strategy.get("exact", True)
            exact_flag = bool(exact)
            return (
                f"self.page.get_by_role({_py_str(role)}, name={_py_str(name)}, "
                f"exact={'True' if exact_flag else 'False'})"
            )
        return f"self.page.get_by_role({_py_str(role)})"

    if kind == "label":
        value = _nonempty_str(strategy.get("value") or strategy.get("label"))
        if not value:
            raise LocatorRegistryError("label locator strategy requires a non-empty 'value'.")
        exact_flag = bool(strategy.get("exact", True))
        return f"self.page.get_by_label({_py_str(value)}, exact={'True' if exact_flag else 'False'})"

    if kind == "placeholder":
        value = _nonempty_str(strategy.get("value") or strategy.get("placeholder"))
        if not value:
            raise LocatorRegistryError("placeholder locator strategy requires a non-empty 'value'.")
        exact_flag = bool(strategy.get("exact", True))
        return f"self.page.get_by_placeholder({_py_str(value)}, exact={'True' if exact_flag else 'False'})"

    if kind == "text":
        value = _nonempty_str(strategy.get("value") or strategy.get("text"))
        if not value:
            raise LocatorRegistryError("text locator strategy requires a non-empty 'value'.")
        exact_flag = bool(strategy.get("exact", True))
        return f"self.page.get_by_text({_py_str(value)}, exact={'True' if exact_flag else 'False'})"

    # kind == "css"
    selector = _nonempty_str(strategy.get("selector") or strategy.get("value"))
    if not selector or selector.startswith("<Locator "):
        raise LocatorRegistryError("css locator strategy requires a valid reusable 'selector'.")
    return f"self.page.locator({_py_str(selector)})"


def canonicalize_python_locator(expression: str) -> str:
    """Normalize a Python Playwright locator expression via AST so quote/whitespace differences match."""
    try:
        parsed = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as error:
        raise LocatorRegistryError(f"Invalid Python locator expression: {error.msg}") from error
    return ast.unparse(parsed)


def suggest_property_name(
    *,
    label: str,
    role: str | None,
    element_id: str,
    used_names: set[str],
) -> str:
    """Generate a clean, collision-free snake_case Python attribute name for a POM locator."""
    cleaned_label = label.strip()
    role_token = (role or "").strip().lower()

    # Phase 1 labels often look like `button "Sign In"` — strip the duplicated role prefix.
    if role_token and cleaned_label.lower().startswith(role_token + " "):
        cleaned_label = cleaned_label[len(role_token):].strip()

    slug = re.sub(r"[^a-zA-Z0-9]+", "_", cleaned_label).strip("_").lower()
    role_slug = re.sub(r"[^a-zA-Z0-9]+", "_", role_token).strip("_").lower()

    if slug and role_slug and not slug.endswith(f"_{role_slug}") and slug != role_slug:
        base = f"{slug}_{role_slug}"
    elif slug:
        base = slug
    elif role_slug:
        base = f"{role_slug}_{element_id.lower()}"
    else:
        base = f"element_{element_id.lower()}"

    # Keep names concise and guaranteed to be valid, non-keyword Python identifiers.
    base = base[:48].rstrip("_") or f"element_{element_id.lower()}"
    if base[0].isdigit():
        base = f"el_{base}"
    if keyword.iskeyword(base):
        base = f"{base}_el"

    candidate = base
    if candidate in used_names:
        suffix = re.sub(r"[^a-zA-Z0-9]+", "_", element_id).strip("_").lower() or "dup"
        candidate = f"{base}_{suffix}"
    counter = 2
    while candidate in used_names:
        candidate = f"{base}_{counter}"
        counter += 1

    used_names.add(candidate)
    return candidate


def build_verified_locator_registry(
    elements: list[dict[str, object]],
    *,
    selected_ids: list[str] | None = None,
) -> dict[str, dict[str, object]]:
    """Compile frozen inspection elements into a grounded, unique Python Playwright locator map.

    Every returned entry has `match_count == 1` and a server-compiled `python_locator`
    so the Coder Agent never invents raw CSS/XPath selectors.
    """
    elements_by_id: dict[str, dict[str, object]] = {}
    for element in elements:
        element_id = _nonempty_str(element.get("element_id"))
        if not element_id:
            raise LocatorRegistryError("Every inspected element must include a non-empty 'element_id'.")
        if element_id in elements_by_id:
            raise LocatorRegistryError(f"Duplicate element_id found in inspection snapshot: {element_id}.")
        elements_by_id[element_id] = element

    if selected_ids is not None:
        missing = [eid for eid in selected_ids if eid not in elements_by_id]
        if missing:
            raise LocatorRegistryError(
                f"Selected element(s) were not found in the frozen inspection snapshot: {', '.join(missing)}."
            )
        target_ids = list(dict.fromkeys(selected_ids))
    else:
        target_ids = list(elements_by_id.keys())

    if not target_ids:
        raise LocatorRegistryError("At least one verified element is required to build a locator registry.")

    registry: dict[str, dict[str, object]] = {}
    used_names: set[str] = set()
    invalid_elements: list[str] = []

    for element_id in target_ids:
        element = elements_by_id[element_id]
        match_count = element.get("match_count")
        if isinstance(match_count, bool) or match_count != 1:
            invalid_elements.append(f"{element_id} (match_count={match_count!r})")
            continue

        strategy = extract_locator_strategy(element)
        if strategy is None:
            invalid_elements.append(f"{element_id} (missing verified locator_strategy)")
            continue

        try:
            python_locator = render_python_locator(strategy)
        except LocatorRegistryError as error:
            invalid_elements.append(f"{element_id} ({error})")
            continue

        label = _nonempty_str(element.get("label")) or element_id
        role = _nonempty_str(element.get("role"))
        suggested_property = suggest_property_name(
            label=label,
            role=role,
            element_id=element_id,
            used_names=used_names,
        )

        registry[element_id] = {
            "element_id": element_id,
            "label": label,
            "role": role,
            "suggested_property": suggested_property,
            "locator_strategy": strategy,
            "python_locator": python_locator,
            "match_count": 1,
            "observed_in_previous_view": bool(element.get("observed_in_previous_view", False)),
        }

    if invalid_elements:
        raise LocatorRegistryError(
            "Cannot build verified locator registry for non-unique or unverified element(s): "
            + "; ".join(invalid_elements)
        )

    return registry


async def generate_pom_code(
    *,
    target_url: str,
    approved_cases: list[dict[str, object]],
    confirmed_rules: list[dict[str, object]],
    frozen_elements: list[dict[str, object]],
    validation_errors: list[str] | None = None,
) -> CodeArtifactPayload:
    """Generate a Python Playwright Page Object Model class + pytest spec from approved cases.

    TODO(Member 1 - Stage 6):
    - Load `prompts/coder_pom.txt` and build the verified locator registry.
    - Call `model_adapter.call_model(...)` with `agent_role="coder"` and `CODER_MODEL`.
    - Support bounded self-correction retries when `validation_errors` is passed in by
      the LangGraph workflow (max 2 retries before returning to human review).
    """
    raise NotImplementedError("TODO(Member 1 - Stage 6): implement generate_pom_code")


async def revise_pom_code(
    *,
    current_code: CodeArtifactPayload,
    feedback: str,
    frozen_elements: list[dict[str, object]],
    failure_context: dict[str, object] | None = None,
) -> CodeArtifactPayload:
    """Revise existing POM + test spec from tester feedback and/or execution failure logs.

    TODO(Member 1 - Stage 6):
    - Load `prompts/coder_revise.txt` and pass `current_code`, `feedback`, verified
      locator registry, and optional failing traceback/case details.
    - Enforce that approved assertions and test intent are never weakened just to pass.
    """
    raise NotImplementedError("TODO(Member 1 - Stage 6): implement revise_pom_code")


async def propose_maintenance_repair(
    *,
    current_code: CodeArtifactPayload,
    confirmed_changes: list[LocatorDiffItem],
    rescan_elements: list[dict[str, object]],
) -> CodeArtifactPayload:
    """Generate a minimal POM repair patch for verified/tester-confirmed locator changes.

    TODO(Member 1 - Stage 6):
    - Load `prompts/maintenance_repair.txt`.
    - Modify only the broken locator properties and `element_bindings` in the Page Object;
      keep untouched methods and all test assertions unchanged.
    """
    raise NotImplementedError("TODO(Member 1 - Stage 6): implement propose_maintenance_repair")


async def draft_ambiguity_clarification(
    *,
    ambiguous_items: list[LocatorDiffItem],
) -> str:
    """Ask the tester a concise evidence-backed clarification question for ambiguous/removed locators.

    TODO(Member 1 - Stage 6):
    - Load `prompts/maintenance_clarify.txt` and call `PLANNER_MODEL` (`agent_role="planner"`).
    - Present the broken locator, affected test IDs, and ranked candidates clearly so the
      tester can pick the right target or decline the repair.
    """
    raise NotImplementedError("TODO(Member 1 - Stage 6): implement draft_ambiguity_clarification")
