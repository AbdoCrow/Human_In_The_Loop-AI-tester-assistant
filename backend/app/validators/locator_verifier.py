"""Layer 4 validator: verify POM locators against frozen inspection observations.

Owner: Member 1 (Artificial Intelligence, Agents & Validators Lead)
"""

import ast

from backend.app.agents.locator_registry import (
    LocatorRegistryError,
    canonicalize_python_locator,
    extract_locator_strategy,
    render_python_locator,
)
from backend.app.schemas.artifacts import CodeArtifactPayload, LocatorCheckResult


PLAYWRIGHT_LOCATOR_METHODS = frozenset({
    "locator",
    "get_by_role",
    "get_by_test_id",
    "get_by_label",
    "get_by_placeholder",
    "get_by_text",
    "get_by_alt_text",
    "get_by_title",
    "query_selector",
    "query_selector_all",
})


def _is_self_page_locator_call(node: ast.AST) -> bool:
    """Return True when `node` is a call like `self.page.locator(...)` or `self.page.get_by_role(...)`."""
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if not isinstance(func, ast.Attribute) or func.attr not in PLAYWRIGHT_LOCATOR_METHODS:
        return False
    owner = func.value
    return (
        isinstance(owner, ast.Attribute)
        and owner.attr == "page"
        and isinstance(owner.value, ast.Name)
        and owner.value.id == "self"
    )


def _extract_self_attr_name(target: ast.AST) -> str | None:
    if (
        isinstance(target, ast.Attribute)
        and isinstance(target.value, ast.Name)
        and target.value.id == "self"
    ):
        return target.attr
    return None


def _extract_pom_locators(tree: ast.Module) -> tuple[dict[str, str], list[str]]:
    """Extract `self.<prop> = self.page.<method>(...)` in `__init__` and flag stray locator calls."""
    bound_locators: dict[str, str] = {}
    stray_errors: list[str] = []
    bound_call_ids: set[int] = set()

    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        for item in node.body:
            if isinstance(item, ast.FunctionDef) and item.name == "__init__":
                for stmt in item.body:
                    prop_name: str | None = None
                    value_node: ast.AST | None = None

                    if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                        prop_name = _extract_self_attr_name(stmt.targets[0])
                        value_node = stmt.value
                    elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                        prop_name = _extract_self_attr_name(stmt.target)
                        value_node = stmt.value

                    if prop_name and value_node is not None and _is_self_page_locator_call(value_node):
                        bound_locators[prop_name] = ast.unparse(value_node)
                        bound_call_ids.add(id(value_node))

    # Flag any `self.page.<locator_method>(...)` call outside bound `__init__` attributes
    # so hallucinated selectors cannot be smuggled inside helper methods.
    for subnode in ast.walk(tree):
        if _is_self_page_locator_call(subnode) and id(subnode) not in bound_call_ids:
            stray_errors.append(
                f"Line {getattr(subnode, 'lineno', '?')}: Unbound Playwright locator call "
                f"`{ast.unparse(subnode)}` must be assigned to `self.<property>` in `__init__` "
                "and declared in `element_bindings`."
            )

    return bound_locators, stray_errors


def verify_pom_locators(
    payload: CodeArtifactPayload,
    frozen_elements: list[dict[str, object]],
) -> tuple[bool, list[LocatorCheckResult], list[str]]:
    """Check every locator call in the Page Object against observed unique elements."""
    try:
        pom_tree = ast.parse(payload.page_object_code, filename=payload.page_object_filename)
    except SyntaxError as error:
        return (
            False,
            [],
            [f"{payload.page_object_filename}:{error.lineno}: SyntaxError: {error.msg}"],
        )

    elements_by_id: dict[str, dict[str, object]] = {
        str(el["element_id"]): el
        for el in frozen_elements
        if isinstance(el, dict) and el.get("element_id")
    }

    pom_locators, stray_errors = _extract_pom_locators(pom_tree)
    errors: list[str] = list(stray_errors)
    checks: list[LocatorCheckResult] = []

    if not pom_locators:
        errors.append("Page Object defines no Playwright locator attributes in `__init__`.")

    # Verify every locator defined in the Page Object's `__init__`.
    for prop_name, raw_expr in pom_locators.items():
        element_id = payload.element_bindings.get(prop_name)
        if not element_id:
            detail = f"POM property `{prop_name}` is missing from `element_bindings`."
            errors.append(detail)
            checks.append(
                LocatorCheckResult(
                    property_name=prop_name,
                    element_id=None,
                    locator_expression=raw_expr,
                    status="unverified",
                    match_count=None,
                    detail=detail,
                )
            )
            continue

        element = elements_by_id.get(element_id)
        if element is None:
            detail = f"POM property `{prop_name}` references unknown element_id `{element_id}`."
            errors.append(detail)
            checks.append(
                LocatorCheckResult(
                    property_name=prop_name,
                    element_id=element_id,
                    locator_expression=raw_expr,
                    status="missing",
                    match_count=0,
                    detail=detail,
                )
            )
            continue

        match_count = element.get("match_count")
        if isinstance(match_count, bool) or match_count != 1:
            detail = (
                f"Element `{element_id}` bound to `{prop_name}` is not unique "
                f"(match_count={match_count!r})."
            )
            errors.append(detail)
            checks.append(
                LocatorCheckResult(
                    property_name=prop_name,
                    element_id=element_id,
                    locator_expression=raw_expr,
                    status="non_unique",
                    match_count=match_count if isinstance(match_count, int) and not isinstance(match_count, bool) else None,
                    detail=detail,
                )
            )
            continue

        strategy = extract_locator_strategy(element)
        if strategy is None:
            detail = f"Element `{element_id}` bound to `{prop_name}` has no verified locator_strategy."
            errors.append(detail)
            checks.append(
                LocatorCheckResult(
                    property_name=prop_name,
                    element_id=element_id,
                    locator_expression=raw_expr,
                    status="unverified",
                    match_count=1,
                    detail=detail,
                )
            )
            continue

        try:
            expected_expr = canonicalize_python_locator(render_python_locator(strategy))
            actual_expr = canonicalize_python_locator(raw_expr)
        except LocatorRegistryError as error:
            detail = f"Locator verification failed for `{prop_name}` ({element_id}): {error}"
            errors.append(detail)
            checks.append(
                LocatorCheckResult(
                    property_name=prop_name,
                    element_id=element_id,
                    locator_expression=raw_expr,
                    status="unverified",
                    match_count=1,
                    detail=detail,
                )
            )
            continue

        if actual_expr != expected_expr:
            detail = (
                f"Locator mismatch for `{prop_name}` ({element_id}): "
                f"expected `{expected_expr}`, got `{actual_expr}`."
            )
            errors.append(detail)
            checks.append(
                LocatorCheckResult(
                    property_name=prop_name,
                    element_id=element_id,
                    locator_expression=raw_expr,
                    status="unverified",
                    match_count=1,
                    detail=detail,
                )
            )
            continue

        checks.append(
            LocatorCheckResult(
                property_name=prop_name,
                element_id=element_id,
                locator_expression=actual_expr,
                status="verified_unique",
                match_count=1,
                detail=None,
            )
        )

    # Flag dangling element_bindings entries that don't correspond to any POM attribute.
    for prop_name, element_id in payload.element_bindings.items():
        if prop_name not in pom_locators:
            detail = (
                f"`element_bindings` declares `{prop_name}` -> `{element_id}`, "
                "but no matching locator attribute exists in the Page Object `__init__`."
            )
            errors.append(detail)
            checks.append(
                LocatorCheckResult(
                    property_name=prop_name,
                    element_id=element_id,
                    locator_expression="",
                    status="missing",
                    match_count=None,
                    detail=detail,
                )
            )

    all_verified = len(errors) == 0 and bool(checks) and all(c.status == "verified_unique" for c in checks)
    return all_verified, checks, errors
