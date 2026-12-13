"""Deterministic Verified Locator Registry: compiles observed DOM strategies into Python Playwright calls.

Pure, zero-LLM module so the Coder Agent never invents raw CSS/XPath selectors and the
Layer 4 validator can verify emitted POM locators against the exact same canonical output.

Owner: Member 1 (Artificial Intelligence, Agents & Validators Lead)
"""

import ast
import json
import keyword
import re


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


def _exact_flag_str(strategy: dict[str, object]) -> str:
    return "True" if bool(strategy.get("exact", True)) else "False"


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

    # Accept `routes/assistant.py:selected_context()` shape where `locator` holds the strategy dict.
    raw_locator = element.get("locator")
    if isinstance(raw_locator, dict):
        kind = _nonempty_str(raw_locator.get("kind"))
        if kind:
            return {**raw_locator, "kind": kind.lower()}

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
            return f"self.page.get_by_role({_py_str(role)}, name={_py_str(name)}, exact={_exact_flag_str(strategy)})"
        return f"self.page.get_by_role({_py_str(role)})"

    if kind in ("label", "placeholder", "text"):
        value = _nonempty_str(strategy.get("value") or strategy.get(kind))
        if not value:
            raise LocatorRegistryError(f"{kind} locator strategy requires a non-empty 'value'.")
        return f"self.page.get_by_{kind}({_py_str(value)}, exact={_exact_flag_str(strategy)})"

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
    """Compile frozen inspection elements into a grounded, unique Python Playwright locator map."""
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
        registry[element_id] = {
            "element_id": element_id,
            "label": label,
            "role": role,
            "suggested_property": suggest_property_name(
                label=label,
                role=role,
                element_id=element_id,
                used_names=used_names,
            ),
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
