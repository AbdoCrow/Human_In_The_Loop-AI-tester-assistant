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
    "frame_locator",
})

LEGACY_PAGE_SELECTOR_METHODS = frozenset({
    "click",
    "dblclick",
    "fill",
    "type",
    "press",
    "check",
    "uncheck",
    "select_option",
    "hover",
    "focus",
    "tap",
    "wait_for_selector",
    "text_content",
    "inner_text",
    "inner_html",
    "get_attribute",
    "is_visible",
    "is_hidden",
    "is_enabled",
    "is_disabled",
    "is_checked",
    "input_value",
})


def collect_page_aliases(func: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """Collect local variable names referring to a Playwright `Page` inside `func`."""
    aliases: set[str] = {"page"}
    for arg in (*func.args.posonlyargs, *func.args.args, *func.args.kwonlyargs):
        ann = arg.annotation
        if (isinstance(ann, ast.Name) and ann.id == "Page") or (
            isinstance(ann, ast.Attribute) and ann.attr == "Page"
        ):
            aliases.add(arg.arg)

    changed = True
    while changed:
        changed = False
        for node in ast.walk(func):
            target: ast.AST | None = None
            value: ast.AST | None = None
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target, value = node.targets[0], node.value
            elif isinstance(node, ast.AnnAssign):
                target, value = node.target, node.value
            if isinstance(target, ast.Name) and value is not None and is_page_receiver(value, aliases):
                if target.id not in aliases:
                    aliases.add(target.id)
                    changed = True
    return aliases


def is_page_receiver(node: ast.AST, page_aliases: set[str]) -> bool:
    """Return True when `node` refers to `page`, `<obj>.page`, or an aliased Page variable."""
    if isinstance(node, ast.Name):
        return node.id in page_aliases
    if isinstance(node, ast.Attribute):
        return node.attr == "page"
    return False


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

    # Flag ANY Playwright locator call outside bound `__init__` attributes (including via
    # `page` param, local aliases, or chained `.locator(...)` on verified locators), plus
    # legacy selector-taking Page methods like `self.page.click("#raw")`.
    for subnode in ast.walk(tree):
        if (
            isinstance(subnode, ast.Call)
            and isinstance(subnode.func, ast.Attribute)
            and subnode.func.attr in PLAYWRIGHT_LOCATOR_METHODS
            and id(subnode) not in bound_call_ids
        ):
            stray_errors.append(
                f"Line {getattr(subnode, 'lineno', '?')}: Unbound Playwright locator call "
                f"`{ast.unparse(subnode)}` must be assigned to `self.<property>` in `__init__` "
                "and declared in `element_bindings`."
            )

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        page_aliases = collect_page_aliases(node)
        for subnode in ast.walk(node):
            if (
                isinstance(subnode, ast.Call)
                and isinstance(subnode.func, ast.Attribute)
                and subnode.func.attr in LEGACY_PAGE_SELECTOR_METHODS
                and is_page_receiver(subnode.func.value, page_aliases)
            ):
                stray_errors.append(
                    f"Line {getattr(subnode, 'lineno', '?')}: Legacy raw-selector Page call "
                    f"`{ast.unparse(subnode.func)}(...)` is disallowed; use a verified Locator "
                    "attribute defined in `__init__`."
                )

    return bound_locators, stray_errors


def _check_pom_self_attributes(tree: ast.Module) -> list[str]:
    """Ensure POM methods never reference undefined `self.<attr>` properties (e.g. dropped in repair)."""
    errors: list[str] = []
    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef) or cls.bases:
            continue
        defined: set[str] = set()
        for item in cls.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                defined.add(item.name)
                if item.name == "__init__":
                    for sub in ast.walk(item):
                        if (
                            isinstance(sub, ast.Attribute)
                            and isinstance(sub.ctx, ast.Store)
                            and isinstance(sub.value, ast.Name)
                            and sub.value.id == "self"
                        ):
                            defined.add(sub.attr)
            elif isinstance(item, ast.Assign):
                for tgt in item.targets:
                    if isinstance(tgt, ast.Name):
                        defined.add(tgt.id)
            elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                defined.add(item.target.id)

        for item in cls.body:
            if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) or item.name == "__init__":
                continue
            for sub in ast.walk(item):
                if (
                    isinstance(sub, ast.Attribute)
                    and isinstance(sub.ctx, ast.Load)
                    and isinstance(sub.value, ast.Name)
                    and sub.value.id == "self"
                    and sub.attr not in defined
                ):
                    errors.append(
                        f"Line {getattr(sub, 'lineno', '?')}: POM method `{cls.name}.{item.name}` "
                        f"references undefined attribute `self.{sub.attr}`."
                    )
    return errors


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
    errors: list[str] = list(stray_errors) + _check_pom_self_attributes(pom_tree)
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
