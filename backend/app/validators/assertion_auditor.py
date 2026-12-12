"""Creative Bonus (+1 pt): Assertion Integrity Auditor.

Detects if an AI-proposed feedback revision or maintenance repair weakened, bypassed,
swallowed, flipped, or deleted Playwright `expect(...)` assertions compared to the
previous approved version.

Owner: Member 1 (Artificial Intelligence, Agents & Validators Lead)
"""

import ast
from collections import Counter
from dataclasses import dataclass


# 4 = exact content/value/URL/count/attribute, 3 = partial/class/CSS,
# 2 = interactive state, 1 = presence/visibility.
MATCHER_STRENGTH: dict[str, int] = {
    "to_have_text": 4,
    "to_have_value": 4,
    "to_have_values": 4,
    "to_have_url": 4,
    "to_have_title": 4,
    "to_have_attribute": 4,
    "to_have_count": 4,
    "to_have_id": 4,
    "to_have_js_property": 4,
    "to_have_accessible_name": 4,
    "to_have_accessible_description": 4,
    "to_have_role": 4,
    "to_match_aria_snapshot": 4,
    "to_contain_text": 3,
    "to_have_class": 3,
    "to_contain_class": 3,
    "to_have_css": 3,
    "to_be_disabled": 2,
    "to_be_enabled": 2,
    "to_be_checked": 2,
    "to_be_editable": 2,
    "to_be_empty": 2,
    "to_be_focused": 2,
    "to_be_hidden": 2,
    "to_be_in_viewport": 2,
    "to_be_ok": 2,
    "to_be_visible": 1,
    "to_be_attached": 1,
}
DEFAULT_MATCHER_STRENGTH = 2
BYPASS_NAMES = frozenset({"skip", "skipif", "xfail"})
WILDCARD_REGEX_PATTERNS = frozenset({".*", ".+", "^.*$", "^.+$", r"[\s\S]*", r"[\s\S]+"})
BENIGN_ASSERTION_KWARGS = frozenset({"timeout"})

TestFunc = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass(frozen=True)
class ExtractedAssertion:
    test_name: str
    matcher: str
    raw_source: str
    negated: bool = False
    strength: int = DEFAULT_MATCHER_STRENGTH
    expected_args: tuple[str, ...] = ()


def _iter_test_functions(tree: ast.Module) -> dict[str, TestFunc]:
    """Collect top-level `test_*` functions and `Test*` class test methods."""
    tests: dict[str, TestFunc] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            tests[node.name] = node
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for member in node.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) and member.name.startswith("test_"):
                    tests[f"{node.name}.{member.name}"] = member
    return tests


def _extract_expected_args(node: ast.Call) -> tuple[str, ...]:
    """Extract behavioral assertion arguments, ignoring benign options like `timeout=...`."""
    args = [ast.unparse(arg) for arg in node.args]
    for kw in node.keywords:
        if kw.arg and kw.arg not in BENIGN_ASSERTION_KWARGS:
            args.append(f"{kw.arg}={ast.unparse(kw.value)}")
    return tuple(args)


def _is_trivial_wildcard_arg(node: ast.AST) -> bool:
    """Detect match-all cheats like `""` or `re.compile(".*")` inside text/URL matchers."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value == "":
        return True
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "compile"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    ):
        return node.args[0].value.strip() in WILDCARD_REGEX_PATTERNS
    return False


def _parse_expect_call(node: ast.Call) -> tuple[str, bool, tuple[str, ...], bool] | None:
    """Parse `expect(...).[not_]to_*(...)` into `(base_matcher, negated, args, is_wildcard_cheat)`."""
    func = node.func
    if not isinstance(func, ast.Attribute):
        return None

    attr, owner, negated = func.attr, func.value, False
    if (
        isinstance(owner, ast.Attribute)
        and owner.attr == "not_"
        and isinstance(owner.value, ast.Call)
        and isinstance(owner.value.func, ast.Name)
        and owner.value.func.id == "expect"
    ):
        negated, base_matcher = True, attr
    elif (
        isinstance(owner, ast.Call)
        and isinstance(owner.func, ast.Name)
        and owner.func.id == "expect"
    ):
        if attr.startswith("not_to_"):
            negated, base_matcher = True, attr.removeprefix("not_")
        else:
            base_matcher = attr
    else:
        return None

    if not base_matcher.startswith("to_"):
        return None

    is_wildcard = base_matcher in ("to_have_text", "to_contain_text", "to_have_url", "to_have_title") and any(
        _is_trivial_wildcard_arg(arg) for arg in node.args
    )
    return base_matcher, negated, _extract_expected_args(node), is_wildcard


def _extract_from_tree(tree: ast.Module) -> dict[str, list[ExtractedAssertion]]:
    grouped: dict[str, list[ExtractedAssertion]] = {}
    for test_name, test_fn in _iter_test_functions(tree).items():
        items: list[ExtractedAssertion] = []
        for node in ast.walk(test_fn):
            if not isinstance(node, ast.Call):
                continue
            parsed = _parse_expect_call(node)
            if parsed is None:
                continue
            base_matcher, negated, arg_sources, is_wildcard = parsed
            strength = 0 if is_wildcard else MATCHER_STRENGTH.get(base_matcher, DEFAULT_MATCHER_STRENGTH)
            items.append(
                ExtractedAssertion(
                    test_name=test_name,
                    matcher=f"not_{base_matcher}" if negated else base_matcher,
                    raw_source=ast.unparse(node),
                    negated=negated,
                    strength=strength,
                    expected_args=arg_sources,
                )
            )
        grouped[test_name] = items
    return grouped


def extract_assertions(spec_code: str) -> list[ExtractedAssertion]:
    """Extract Playwright `expect(...).to_*` assertions per test function via AST."""
    grouped = _extract_from_tree(ast.parse(spec_code))
    return [item for items in grouped.values() for item in items]


def _contains_expect(nodes: list[ast.stmt]) -> bool:
    return any(
        isinstance(sub, ast.Call) and _parse_expect_call(sub) is not None
        for stmt in nodes
        for sub in ast.walk(stmt)
    )


def _find_bypasses(test_fn: TestFunc) -> set[str]:
    """Detect skip/xfail markers, swallowed `try/except` assertions, and dead assertions."""
    bypasses: set[str] = set()

    for decorator in test_fn.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        name = target.attr if isinstance(target, ast.Attribute) else (target.id if isinstance(target, ast.Name) else "")
        if name in BYPASS_NAMES:
            bypasses.add(f"@{name}")

    for sub in ast.walk(test_fn):
        if isinstance(sub, ast.Call):
            fn_name = sub.func.attr if isinstance(sub.func, ast.Attribute) else (
                sub.func.id if isinstance(sub.func, ast.Name) else ""
            )
            if fn_name in ("skip", "xfail"):
                bypasses.add(f"{fn_name}()")
        elif isinstance(sub, ast.Try) and sub.handlers and _contains_expect(sub.body):
            bypasses.add("try/except swallowing expect(...)")
        elif isinstance(sub, ast.If) and isinstance(sub.test, ast.Constant) and sub.test.value is False:
            if _contains_expect(sub.body):
                bypasses.add("dead `if False:` around expect(...)")

    # Detect early unconditional `return` placed before an `expect(...)` in the function body.
    seen_return = False
    for stmt in test_fn.body:
        if seen_return and _contains_expect([stmt]):
            bypasses.add("unreachable expect(...) after return")
            break
        if isinstance(stmt, ast.Return):
            seen_return = True

    return bypasses


def _check_strength_and_count(
    test_name: str,
    prev: list[ExtractedAssertion],
    proposed: list[ExtractedAssertion],
) -> list[str]:
    issues: list[str] = []
    if len(proposed) < len(prev):
        issues.append(
            f"Assertion integrity violation: test `{test_name}` reduced `expect(...)` "
            f"assertions from {len(prev)} to {len(proposed)}."
        )

    for item in proposed:
        if item.strength == 0:
            issues.append(
                f"Assertion integrity violation: test `{test_name}` uses a trivial match-all "
                f"assertion `{item.raw_source}`."
            )

    prev_tiers = sorted((a.strength for a in prev), reverse=True)
    new_tiers = sorted((a.strength for a in proposed), reverse=True)
    for old_tier, new_tier in zip(prev_tiers, new_tiers):
        if new_tier < old_tier:
            prev_names = ", ".join(a.matcher for a in prev)
            new_names = ", ".join(a.matcher for a in proposed)
            issues.append(
                f"Assertion integrity violation: test `{test_name}` weakened assertion strength "
                f"(tier {old_tier} -> {new_tier}; previous: [{prev_names}], proposed: [{new_names}])."
            )
            break
    return issues


def _check_polarity_flips(
    test_name: str,
    prev: list[ExtractedAssertion],
    proposed: list[ExtractedAssertion],
) -> list[str]:
    prev_counts = Counter((a.matcher.removeprefix("not_"), a.negated) for a in prev)
    new_counts = Counter((a.matcher.removeprefix("not_"), a.negated) for a in proposed)
    issues: list[str] = []
    for (base, was_negated), old_count in prev_counts.items():
        if new_counts[(base, was_negated)] < old_count and new_counts[(base, not was_negated)] > prev_counts[(base, not was_negated)]:
            issues.append(
                f"Assertion integrity violation: test `{test_name}` flipped polarity of "
                f"`{base}` (negated={was_negated} -> {not was_negated})."
            )
    return issues


def _check_strict_literals(
    test_name: str,
    prev: list[ExtractedAssertion],
    proposed: list[ExtractedAssertion],
) -> list[str]:
    prev_args = Counter(a.expected_args for a in prev if a.expected_args)
    new_args = Counter(a.expected_args for a in proposed if a.expected_args)
    return [
        f"Assertion integrity violation: maintenance repair altered expected assertion value(s) "
        f"{args} in test `{test_name}`."
        for args, count in prev_args.items()
        if new_args[args] < count
    ]


def audit_assertion_integrity(
    previous_spec_code: str,
    proposed_spec_code: str,
    *,
    strict_literals: bool = False,
) -> tuple[bool, list[str]]:
    """Compare previous vs. proposed assertions and flag weakening, bypasses, or removal."""
    try:
        previous_tree = ast.parse(previous_spec_code)
        proposed_tree = ast.parse(proposed_spec_code)
    except SyntaxError as error:
        return False, [f"Assertion integrity audit failed due to syntax error: {error.msg}."]

    previous_tests = _iter_test_functions(previous_tree)
    proposed_tests = _iter_test_functions(proposed_tree)
    previous_by_test = _extract_from_tree(previous_tree)
    proposed_by_test = _extract_from_tree(proposed_tree)

    violations: list[str] = []
    for test_name, prev_fn in previous_tests.items():
        new_fn = proposed_tests.get(test_name)
        if new_fn is None:
            violations.append(
                f"Assertion integrity violation: test `{test_name}` was removed in the proposed revision."
            )
            continue

        new_bypasses = _find_bypasses(new_fn) - _find_bypasses(prev_fn)
        if new_bypasses:
            violations.append(
                f"Assertion integrity violation: test `{test_name}` introduced bypass(es): "
                f"{', '.join(sorted(new_bypasses))}."
            )

        prev_assertions = previous_by_test.get(test_name, [])
        new_assertions = proposed_by_test.get(test_name, [])
        if not prev_assertions:
            continue

        violations.extend(_check_strength_and_count(test_name, prev_assertions, new_assertions))
        violations.extend(_check_polarity_flips(test_name, prev_assertions, new_assertions))
        if strict_literals:
            violations.extend(_check_strict_literals(test_name, prev_assertions, new_assertions))

    return len(violations) == 0, violations
