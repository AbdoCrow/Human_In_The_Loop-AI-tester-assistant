"""Creative Bonus (+1 pt): Assertion Integrity Auditor.

Detects if an AI-proposed feedback revision or maintenance repair weakened, bypassed,
swallowed, flipped, or deleted Playwright `expect(...)` assertions compared to the
previous approved version.

Owner: Member 1 (Artificial Intelligence, Agents & Validators Lead)
"""

import ast
from collections import Counter
from dataclasses import dataclass
import re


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
    target: str = ""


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


def _collect_local_string_consts(func: TestFunc) -> dict[str, str]:
    consts: dict[str, str] = {}
    for node in ast.walk(func):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            tgt, val = node.targets[0], node.value
            if isinstance(tgt, ast.Name) and isinstance(val, ast.Constant) and isinstance(val.value, str):
                consts[tgt.id] = val.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                consts[node.target.id] = node.value.value
    return consts


def _resolve_str_node(node: ast.AST, local_consts: dict[str, str]) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in local_consts:
        return local_consts[node.id]
    return None


def _is_trivial_regex_pattern(pattern: str) -> bool:
    stripped = pattern.strip()
    if stripped == "" or stripped in WILDCARD_REGEX_PATTERNS:
        return True
    try:
        compiled = re.compile(pattern)
    except re.error:
        return False
    if compiled.search("") is not None:
        return True
    return all(compiled.fullmatch(sample) is not None for sample in ("a", "0", " "))


def _is_trivial_wildcard_arg(node: ast.AST, local_consts: dict[str, str] | None = None) -> bool:
    """Detect match-all cheats like `""`, `re.compile(".*?")`, `re.compile("a|")`, or aliased patterns."""
    consts = local_consts or {}
    direct_str = _resolve_str_node(node, consts)
    if direct_str == "":
        return True
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "compile"
    ):
        pat_node: ast.AST | None = node.args[0] if node.args else None
        if pat_node is None:
            for kw in node.keywords:
                if kw.arg == "pattern":
                    pat_node = kw.value
                    break
        if pat_node is not None:
            resolved = _resolve_str_node(pat_node, consts)
            if resolved is not None:
                return _is_trivial_regex_pattern(resolved)
    return False


def _parse_expect_call(
    node: ast.Call,
    local_consts: dict[str, str] | None = None,
) -> tuple[str, bool, tuple[str, ...], bool, str] | None:
    """Parse `expect(target).[not_]to_*(...)` into `(base_matcher, negated, args, is_wildcard, target)`."""
    func = node.func
    if not isinstance(func, ast.Attribute):
        return None

    attr, owner, negated = func.attr, func.value, False
    expect_call: ast.Call | None = None
    if (
        isinstance(owner, ast.Attribute)
        and owner.attr == "not_"
        and isinstance(owner.value, ast.Call)
        and isinstance(owner.value.func, ast.Name)
        and owner.value.func.id == "expect"
    ):
        negated, base_matcher, expect_call = True, attr, owner.value
    elif (
        isinstance(owner, ast.Call)
        and isinstance(owner.func, ast.Name)
        and owner.func.id == "expect"
    ):
        expect_call = owner
        if attr.startswith("not_to_"):
            negated, base_matcher = True, attr.removeprefix("not_")
        else:
            base_matcher = attr
    else:
        return None

    if not base_matcher.startswith("to_"):
        return None

    target_src = ast.unparse(expect_call.args[0]) if expect_call.args else ""
    is_wildcard = base_matcher in ("to_have_text", "to_contain_text", "to_have_url", "to_have_title") and any(
        _is_trivial_wildcard_arg(arg, local_consts) for arg in node.args
    )
    return base_matcher, negated, _extract_expected_args(node), is_wildcard, target_src


def _collect_module_helpers(tree: ast.Module) -> dict[str, TestFunc]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("test_")
    }


def _called_helper_names(func: TestFunc, helpers: dict[str, TestFunc]) -> set[str]:
    called: set[str] = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in helpers:
            called.add(node.func.id)
    return called


def _extract_from_func(test_name: str, func: TestFunc) -> list[ExtractedAssertion]:
    local_consts = _collect_local_string_consts(func)
    items: list[ExtractedAssertion] = []
    for node in ast.walk(func):
        if not isinstance(node, ast.Call):
            continue
        parsed = _parse_expect_call(node, local_consts)
        if parsed is None:
            continue
        base_matcher, negated, arg_sources, is_wildcard, target_src = parsed
        strength = 0 if is_wildcard else MATCHER_STRENGTH.get(base_matcher, DEFAULT_MATCHER_STRENGTH)
        items.append(
            ExtractedAssertion(
                test_name=test_name,
                matcher=f"not_{base_matcher}" if negated else base_matcher,
                raw_source=ast.unparse(node),
                negated=negated,
                strength=strength,
                expected_args=arg_sources,
                target=target_src,
            )
        )
    return items


def _extract_from_tree(tree: ast.Module) -> dict[str, list[ExtractedAssertion]]:
    helpers = _collect_module_helpers(tree)
    grouped: dict[str, list[ExtractedAssertion]] = {}
    for test_name, test_fn in _iter_test_functions(tree).items():
        items = _extract_from_func(test_name, test_fn)
        for helper_name in sorted(_called_helper_names(test_fn, helpers)):
            items.extend(_extract_from_func(test_name, helpers[helper_name]))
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


def _eval_static_bool(node: ast.AST) -> bool | None:
    if isinstance(node, ast.Constant):
        return bool(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        inner = _eval_static_bool(node.operand)
        return None if inner is None else not inner
    if (
        isinstance(node, ast.Compare)
        and len(node.ops) == 1
        and len(node.comparators) == 1
        and isinstance(node.left, ast.Constant)
        and isinstance(node.comparators[0], ast.Constant)
    ):
        left, right, op = node.left.value, node.comparators[0].value, node.ops[0]
        if isinstance(op, ast.Eq):
            return left == right
        if isinstance(op, ast.NotEq):
            return left != right
        if isinstance(op, ast.Is):
            return left is right
        if isinstance(op, ast.IsNot):
            return left is not right
    return None


def _is_empty_iterable(node: ast.AST) -> bool:
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)) and len(node.elts) == 0:
        return True
    if isinstance(node, ast.Constant) and node.value == "":
        return True
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "range"
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Constant)
        and node.args[0].value == 0
    ):
        return True
    return False


def _stmt_always_returns(stmt: ast.stmt) -> bool:
    if isinstance(stmt, ast.Return):
        return True
    if isinstance(stmt, ast.If) and _eval_static_bool(stmt.test) is True:
        return any(_stmt_always_returns(inner) for inner in stmt.body)
    return False


def _has_unreachable_expect_after_return(stmts: list[ast.stmt]) -> bool:
    seen_return = False
    for stmt in stmts:
        if seen_return and _contains_expect([stmt]):
            return True
        if _stmt_always_returns(stmt):
            seen_return = True
        for child_list_name in ("body", "orelse", "finalbody"):
            child_list = getattr(stmt, child_list_name, None)
            if isinstance(child_list, list) and _has_unreachable_expect_after_return(child_list):
                return True
    return False


def _find_module_bypasses(tree: ast.Module) -> set[str]:
    """Detect module-level `pytestmark = pytest.mark.skip / skipif / xfail`."""
    bypasses: set[str] = set()
    for stmt in tree.body:
        targets: list[ast.AST] = []
        value: ast.AST | None = None
        if isinstance(stmt, ast.Assign):
            targets, value = stmt.targets, stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            targets, value = [stmt.target], stmt.value
        if value is None or not any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in targets):
            continue
        for sub in ast.walk(value):
            name = (
                sub.attr
                if isinstance(sub, ast.Attribute)
                else (sub.id if isinstance(sub, ast.Name) else "")
            )
            if name in BYPASS_NAMES:
                bypasses.add(f"module pytestmark.{name}")
    return bypasses


def _find_bypasses(test_fn: TestFunc) -> set[str]:
    """Detect skip/xfail markers, swallowed `try/except` or `raises`, and dead/uncalled assertions."""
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
            if fn_name in ("skip", "xfail", "importorskip"):
                bypasses.add(f"{fn_name}()")
        elif isinstance(sub, ast.Try) and sub.handlers and _contains_expect(sub.body):
            bypasses.add("try/except swallowing expect(...)")
        elif isinstance(sub, (ast.With, ast.AsyncWith)) and _contains_expect(sub.body):
            for item in sub.items:
                ctx = item.context_expr
                if isinstance(ctx, ast.Call):
                    ctx_name = ctx.func.attr if isinstance(ctx.func, ast.Attribute) else (
                        ctx.func.id if isinstance(ctx.func, ast.Name) else ""
                    )
                    if ctx_name in ("raises", "suppress"):
                        bypasses.add(f"with {ctx_name}() swallowing expect(...)")
        elif isinstance(sub, ast.If) and _eval_static_bool(sub.test) is False and _contains_expect(sub.body):
            bypasses.add("dead `if` branch around expect(...)")
        elif isinstance(sub, ast.While) and _eval_static_bool(sub.test) is False and _contains_expect(sub.body):
            bypasses.add("dead `while` loop around expect(...)")
        elif isinstance(sub, ast.Lambda) and any(
            isinstance(n, ast.Call) and _parse_expect_call(n) is not None for n in ast.walk(sub.body)
        ):
            bypasses.add("lambda wrapping expect(...)")
        elif sub is not test_fn and isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and _contains_expect(sub.body):
            bypasses.add("nested function wrapping expect(...)")
        elif isinstance(sub, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            if any(_is_empty_iterable(gen.iter) for gen in sub.generators) and any(
                isinstance(n, ast.Call) and _parse_expect_call(n) is not None for n in ast.walk(sub)
            ):
                bypasses.add("empty comprehension around expect(...)")

    if _has_unreachable_expect_after_return(test_fn.body):
        bypasses.add("unreachable expect(...) after return")

    return bypasses


def find_spec_bypasses(tree: ast.Module) -> list[str]:
    """Return any module-level or test-level assertion bypasses/wildcards in a spec (for fresh code too)."""
    issues: list[str] = []
    module_bypasses = _find_module_bypasses(tree)
    if module_bypasses:
        issues.append(
            f"Assertion integrity violation: module defines bypass(es): {', '.join(sorted(module_bypasses))}."
        )
    helpers = _collect_module_helpers(tree)
    extracted = _extract_from_tree(tree)
    for test_name, test_fn in _iter_test_functions(tree).items():
        bypasses = set(_find_bypasses(test_fn))
        for helper_name in _called_helper_names(test_fn, helpers):
            bypasses |= _find_bypasses(helpers[helper_name])
        if bypasses:
            issues.append(
                f"Assertion integrity violation: test `{test_name}` contains bypass(es): "
                f"{', '.join(sorted(bypasses))}."
            )
        for item in extracted.get(test_name, []):
            if item.strength == 0:
                issues.append(
                    f"Assertion integrity violation: test `{test_name}` uses a trivial match-all "
                    f"assertion `{item.raw_source}`."
                )
    return issues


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
    prev_sigs = Counter((a.target, a.matcher, a.expected_args) for a in prev)
    new_sigs = Counter((a.target, a.matcher, a.expected_args) for a in proposed)
    return [
        f"Assertion integrity violation: maintenance repair altered assertion "
        f"`expect({target}).{matcher}({', '.join(args)})` in test `{test_name}`."
        for (target, matcher, args), count in prev_sigs.items()
        if new_sigs[(target, matcher, args)] < count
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
    previous_helpers = _collect_module_helpers(previous_tree)
    proposed_helpers = _collect_module_helpers(proposed_tree)
    previous_by_test = _extract_from_tree(previous_tree)
    proposed_by_test = _extract_from_tree(proposed_tree)

    violations: list[str] = []
    new_module_bypasses = _find_module_bypasses(proposed_tree) - _find_module_bypasses(previous_tree)
    if new_module_bypasses:
        violations.append(
            f"Assertion integrity violation: module introduced bypass(es): "
            f"{', '.join(sorted(new_module_bypasses))}."
        )

    for test_name, prev_fn in previous_tests.items():
        new_fn = proposed_tests.get(test_name)
        if new_fn is None:
            violations.append(
                f"Assertion integrity violation: test `{test_name}` was removed in the proposed revision."
            )
            continue

        prev_bypasses = set(_find_bypasses(prev_fn))
        for h in _called_helper_names(prev_fn, previous_helpers):
            prev_bypasses |= _find_bypasses(previous_helpers[h])
        new_bypasses = set(_find_bypasses(new_fn))
        for h in _called_helper_names(new_fn, proposed_helpers):
            new_bypasses |= _find_bypasses(proposed_helpers[h])
        added_bypasses = new_bypasses - prev_bypasses
        if added_bypasses:
            violations.append(
                f"Assertion integrity violation: test `{test_name}` introduced bypass(es): "
                f"{', '.join(sorted(added_bypasses))}."
            )

        prev_assertions = previous_by_test.get(test_name, [])
        new_assertions = proposed_by_test.get(test_name, [])
        if not prev_assertions:
            continue

        violations.extend(_check_strength_and_count(test_name, prev_assertions, new_assertions))
        violations.extend(_check_polarity_flips(test_name, prev_assertions, new_assertions))
        if strict_literals:
            violations.extend(_check_strict_literals(test_name, prev_assertions, new_assertions))

    for test_name, new_fn in proposed_tests.items():
        if test_name in previous_tests:
            continue
        added_test_bypasses = set(_find_bypasses(new_fn))
        for h in _called_helper_names(new_fn, proposed_helpers):
            added_test_bypasses |= _find_bypasses(proposed_helpers[h])
        if added_test_bypasses:
            violations.append(
                f"Assertion integrity violation: newly added test `{test_name}` contains bypass(es): "
                f"{', '.join(sorted(added_test_bypasses))}."
            )
        for item in proposed_by_test.get(test_name, []):
            if item.strength == 0:
                violations.append(
                    f"Assertion integrity violation: newly added test `{test_name}` uses a trivial "
                    f"match-all assertion `{item.raw_source}`."
                )

    return len(violations) == 0, violations
