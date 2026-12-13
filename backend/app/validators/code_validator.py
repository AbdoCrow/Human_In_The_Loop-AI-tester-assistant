"""4-layer pre-execution static validator for AI-generated Playwright Python POM code.

Owner: Member 1 (Artificial Intelligence, Agents & Validators Lead)
"""

import ast
import re
from pathlib import Path

from backend.app.schemas.artifacts import CodeArtifactPayload, ValidationReport
from backend.app.validators.assertion_auditor import (
    MATCHER_STRENGTH,
    _iter_test_functions,
    audit_assertion_integrity,
    find_spec_bypasses,
)
from backend.app.validators.locator_verifier import (
    LEGACY_PAGE_SELECTOR_METHODS,
    PLAYWRIGHT_LOCATOR_METHODS,
    collect_page_aliases,
    is_page_receiver,
    verify_pom_locators,
)


ALLOWED_IMPORT_ROOTS = frozenset({"playwright", "pytest", "re", "typing"})
ALLOWED_PLAYWRIGHT_MODULES = frozenset({"playwright.sync_api"})
ALLOWED_PLAYWRIGHT_SYMBOLS = frozenset({
    "Page",
    "Locator",
    "expect",
    "FrameLocator",
    "Response",
    "TimeoutError",
})
SAFE_DUNDER_ATTRS = frozenset({"__init__"})
BLOCKED_CALL_NAMES = frozenset({
    "eval",
    "exec",
    "compile",
    "open",
    "__import__",
    "input",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "breakpoint",
    "memoryview",
})
BLOCKED_ATTRIBUTES = frozenset({
    "system",
    "popen",
    "spawn",
    "subprocess",
    "shutil",
    "pathlib",
    "sleep",
    "tb_frame",
    "tb_next",
    "f_globals",
    "f_locals",
    "f_builtins",
    "f_back",
    "f_code",
    "gi_frame",
    "cr_frame",
    "ag_frame",
    "importorskip",
    "get_type_hints",
    "sync_playwright",
    "evaluate",
    "evaluate_handle",
    "evaluate_all",
    "add_init_script",
    "expose_function",
    "expose_binding",
    "request",
})
BLOCKED_NAME_REFS = frozenset({
    "__builtins__",
    "__import__",
    "__loader__",
    "__spec__",
    "importorskip",
    "get_type_hints",
    "sync_playwright",
}) | (BLOCKED_CALL_NAMES - {"input"})
RESERVED_FILENAMES = frozenset({"conftest.py"})
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:/[A-Za-z_][A-Za-z0-9_]*)*\.py$")


def validate_safe_artifact_filename(filename: str, label: str = "artifact_filename") -> str | None:
    """Return an error string if `filename` is unsafe (traversal, drive/abs path, conftest.py)."""
    cleaned = filename.strip()
    if (
        not _SAFE_FILENAME_RE.fullmatch(cleaned)
        or Path(cleaned).name.lower() in RESERVED_FILENAMES
    ):
        return f"{label} must be a safe relative .py path (got {filename!r})."
    return None


def validate_artifact_filenames(payload: CodeArtifactPayload) -> list[str]:
    """Validate both POM and test spec filenames before code is approved or written to disk."""
    errors: list[str] = []
    for label, filename in (
        ("page_object_filename", payload.page_object_filename),
        ("test_spec_filename", payload.test_spec_filename),
    ):
        err = validate_safe_artifact_filename(filename, label)
        if err:
            errors.append(f"Security violation: {err}")
    return errors


def validate_python_syntax(code: str, filename: str) -> tuple[ast.Module | None, list[str]]:
    """Layer 1: Parse Python code via `ast.parse` and report exact syntax errors."""
    try:
        return ast.parse(code, filename=filename), []
    except SyntaxError as error:
        return None, [f"{filename}:{error.lineno}: SyntaxError: {error.msg}"]


def _resolve_allowed_local_modules(page_object_filename: str) -> set[str]:
    """Derive the exact importable module path for the generated Page Object file."""
    normalized = page_object_filename.replace("\\", "/").strip("/")
    path = Path(normalized)
    parts = [part for part in path.with_suffix("").parts if part and part != "."]
    if parts and all(part.isidentifier() for part in parts):
        return {".".join(parts)}
    return set()


class _SecurityASTVisitor(ast.NodeVisitor):
    def __init__(self, filename: str, allowed_local_modules: set[str]):
        self.filename = filename
        self.allowed_local_modules = allowed_local_modules
        self.allowed_parent_to_stems: dict[str, set[str]] = {}
        for mod in allowed_local_modules:
            if "." in mod:
                parent, child = mod.rsplit(".", 1)
                self.allowed_parent_to_stems.setdefault(parent, set()).add(child)
        self.errors: list[str] = []

    def _is_module_allowed(self, module_name: str) -> bool:
        if module_name in self.allowed_local_modules:
            return True
        root = module_name.split(".")[0]
        if root == "playwright":
            return module_name in ALLOWED_PLAYWRIGHT_MODULES
        return root in ALLOWED_IMPORT_ROOTS

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if not self._is_module_allowed(alias.name):
                self.errors.append(
                    f"{self.filename}:{node.lineno}: Security violation: "
                    f"import of `{alias.name}` is not allowed."
                )
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        if any(alias.name == "*" for alias in node.names):
            self.errors.append(
                f"{self.filename}:{node.lineno}: Security violation: "
                f"wildcard import from `{'.' * node.level}{module}` is not allowed."
            )

        if node.level > 0:
            if node.level != 1 or module not in self.allowed_local_modules:
                self.errors.append(
                    f"{self.filename}:{node.lineno}: Security violation: "
                    f"relative import from `{'.' * node.level}{module}` is not allowed."
                )
            self.generic_visit(node)
            return

        if self._is_module_allowed(module):
            for alias in node.names:
                if alias.name == "*":
                    continue
                if module == "playwright.sync_api" and alias.name not in ALLOWED_PLAYWRIGHT_SYMBOLS:
                    self.errors.append(
                        f"{self.filename}:{node.lineno}: Security violation: "
                        f"import of `{alias.name}` from `{module}` is not allowed."
                    )
                elif alias.name in BLOCKED_ATTRIBUTES or alias.name in BLOCKED_NAME_REFS:
                    self.errors.append(
                        f"{self.filename}:{node.lineno}: Security violation: "
                        f"import of `{alias.name}` from `{module}` is blocked."
                    )
            self.generic_visit(node)
            return

        # Support `from pages import login_page` only when importing the generated POM stem.
        allowed_children = self.allowed_parent_to_stems.get(module, set())
        if allowed_children and all(alias.name in allowed_children for alias in node.names):
            self.generic_visit(node)
            return

        self.errors.append(
            f"{self.filename}:{node.lineno}: Security violation: "
            f"import from `{module}` is not allowed."
        )
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Name) and node.func.id in BLOCKED_CALL_NAMES:
            self.errors.append(
                f"{self.filename}:{node.lineno}: Security violation: "
                f"call to `{node.func.id}()` is blocked."
            )
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        is_blocked_dunder = (
            node.attr.startswith("__")
            and node.attr.endswith("__")
            and node.attr not in SAFE_DUNDER_ATTRS
        )
        if is_blocked_dunder or node.attr in BLOCKED_ATTRIBUTES:
            self.errors.append(
                f"{self.filename}:{node.lineno}: Security violation: "
                f"access to attribute `.{node.attr}` is blocked."
            )
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id in BLOCKED_NAME_REFS:
            self.errors.append(
                f"{self.filename}:{node.lineno}: Security violation: "
                f"access to `{node.id}` is blocked."
            )
        self.generic_visit(node)


def validate_ast_security(
    tree: ast.Module,
    filename: str,
    allowed_local_modules: set[str] | None = None,
) -> list[str]:
    """Layer 2: Enforce strict AST import, builtin call, and attribute allowlist."""
    visitor = _SecurityASTVisitor(filename, allowed_local_modules or set())
    visitor.visit(tree)
    return visitor.errors


def _is_tautological_assert(node: ast.Assert) -> bool:
    test = node.test
    if isinstance(test, ast.Constant):
        return bool(test.value) is True
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and len(test.comparators) == 1:
        if isinstance(test.ops[0], (ast.Eq, ast.Is)):
            return ast.dump(test.left) == ast.dump(test.comparators[0])
    return False


def _has_valid_pom_init(cls: ast.ClassDef) -> bool:
    for item in cls.body:
        if isinstance(item, ast.FunctionDef) and item.name == "__init__":
            arg_names = [arg.arg for arg in item.args.args]
            if len(arg_names) >= 2 and arg_names[0] == "self" and arg_names[1] == "page":
                return True
    return False


_NON_UI_PRIMITIVE_CALLS = frozenset({"str", "int", "float", "bool", "bytes", "list", "dict", "tuple", "set"})


def _is_valid_expect_subject(subject: ast.AST) -> bool:
    """Return True when `expect(subject)` plausibly targets a Playwright Page or Locator."""
    if isinstance(
        subject,
        (
            ast.Constant,
            ast.JoinedStr,
            ast.FormattedValue,
            ast.List,
            ast.Tuple,
            ast.Dict,
            ast.Set,
            ast.BinOp,
            ast.UnaryOp,
            ast.BoolOp,
            ast.Compare,
            ast.Lambda,
            ast.ListComp,
            ast.SetComp,
            ast.DictComp,
            ast.GeneratorExp,
            ast.IfExp,
        ),
    ):
        return False
    if isinstance(subject, ast.Call) and isinstance(subject.func, ast.Name):
        return subject.func.id not in _NON_UI_PRIMITIVE_CALLS
    return isinstance(subject, (ast.Name, ast.Attribute, ast.Subscript, ast.Call))


def _normalize_test_id_variants(test_id: str) -> tuple[str, str]:
    snake = re.sub(r"[^a-z0-9]+", "_", test_id.lower()).strip("_")
    compact = re.sub(r"[^a-z0-9]+", "", test_id.lower())
    return snake, compact


def validate_pom_structure(
    pom_tree: ast.Module,
    spec_tree: ast.Module,
    expected_test_ids: list[str],
) -> list[str]:
    """Layer 3: Verify POM separation, test coverage, and meaningful Playwright assertions."""
    errors: list[str] = []

    pom_classes = [node for node in pom_tree.body if isinstance(node, ast.ClassDef)]
    if not pom_classes:
        errors.append("Page Object file must define at least one Page Object class.")
    elif not any(_has_valid_pom_init(cls) for cls in pom_classes):
        errors.append("Page Object class must define `__init__(self, page: Page)`.")

    pom_test_funcs = [
        node.name
        for node in pom_tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
    ]
    if pom_test_funcs:
        errors.append(
            f"Page Object file must not contain pytest test functions: {', '.join(pom_test_funcs)}."
        )

    spec_test_map = _iter_test_functions(spec_tree)
    spec_tests = list(spec_test_map.values())
    if not spec_tests:
        errors.append("Test specification file must define at least one `def test_*` function.")
        return errors

    # Verify every expected approved test_id is represented by a test function.
    spec_test_names_lower = [fn.name.lower() for fn in spec_tests]
    for test_id in expected_test_ids:
        snake, compact = _normalize_test_id_variants(test_id)
        if not any(snake in name or compact in name.replace("_", "") for name in spec_test_names_lower):
            errors.append(
                f"Test specification is missing a test function covering approved test ID `{test_id}`."
            )

    # Verify the spec instantiates at least one Page Object class from `pom_tree`.
    pom_class_names = {cls.name for cls in pom_classes}
    instantiates_pom = False
    for node in ast.walk(spec_tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in pom_class_names:
                instantiates_pom = True
                break
            if isinstance(node.func, ast.Attribute) and node.func.attr in pom_class_names:
                instantiates_pom = True
                break
    if pom_class_names and not instantiates_pom:
        errors.append(
            "Test specification must instantiate a Page Object class defined in the Page Object file "
            f"({', '.join(sorted(pom_class_names))})."
        )

    # Block raw locator and legacy selector Page calls anywhere in `spec_tree` (including helpers).
    all_spec_funcs = [
        node for node in ast.walk(spec_tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    reported_raw_calls: set[int] = set()
    for fn in all_spec_funcs:
        page_aliases = collect_page_aliases(fn)
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            attr = node.func.attr
            owner = node.func.value
            if attr in PLAYWRIGHT_LOCATOR_METHODS and id(node) not in reported_raw_calls:
                reported_raw_calls.add(id(node))
                errors.append(
                    f"Function `{fn.name}` (line {node.lineno}) calls raw "
                    f"`{ast.unparse(node.func)}(...)` directly; move locators into the Page Object."
                )
            elif (
                attr in LEGACY_PAGE_SELECTOR_METHODS
                and is_page_receiver(owner, page_aliases)
                and id(node) not in reported_raw_calls
            ):
                reported_raw_calls.add(id(node))
                errors.append(
                    f"Function `{fn.name}` (line {node.lineno}) calls raw "
                    f"`{ast.unparse(node.func)}(...)` directly; use a Page Object method instead."
                )
    for node in ast.walk(spec_tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in PLAYWRIGHT_LOCATOR_METHODS
            and id(node) not in reported_raw_calls
        ):
            reported_raw_calls.add(id(node))
            errors.append(
                f"Line {node.lineno}: Test specification calls raw "
                f"`{ast.unparse(node.func)}(...)` directly; move locators into the Page Object."
            )

    # Inspect each test function for tautologies and valid web-first UI `expect(...)` assertions.
    for test_fn in spec_tests:
        has_valid_expect = False
        for node in ast.walk(test_fn):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                attr = node.func.attr
                owner = node.func.value
                # Check `expect(subject).[not_]to_*(...)` for real Python Playwright UI assertions.
                is_expect_chain = False
                base_matcher: str | None = None
                expect_call: ast.Call | None = None
                if (
                    isinstance(owner, ast.Attribute)
                    and owner.attr == "not_"
                    and isinstance(owner.value, ast.Call)
                    and isinstance(owner.value.func, ast.Name)
                    and owner.value.func.id == "expect"
                ):
                    is_expect_chain, base_matcher, expect_call = True, attr, owner.value
                elif (
                    isinstance(owner, ast.Call)
                    and isinstance(owner.func, ast.Name)
                    and owner.func.id == "expect"
                ):
                    is_expect_chain, expect_call = True, owner
                    base_matcher = attr.removeprefix("not_") if attr.startswith("not_to_") else attr

                if is_expect_chain and expect_call is not None:
                    if base_matcher not in MATCHER_STRENGTH:
                        errors.append(
                            f"Test `{test_fn.name}` (line {node.lineno}) uses unsupported Playwright "
                            f"assertion matcher `.{attr}(...)`; use a Python Playwright web-first matcher."
                        )
                    elif len(expect_call.args) != 1 or not _is_valid_expect_subject(expect_call.args[0]):
                        errors.append(
                            f"Test `{test_fn.name}` (line {node.lineno}) calls `{ast.unparse(expect_call)}` "
                            "on a non-UI literal/expression; assert on a Playwright Page or Page Object Locator."
                        )
                    else:
                        has_valid_expect = True
            elif isinstance(node, ast.Assert) and _is_tautological_assert(node):
                errors.append(
                    f"Test `{test_fn.name}` (line {node.lineno}) contains a tautological assertion "
                    f"`{ast.unparse(node)}`; use a meaningful Playwright `expect(...)` check."
                )

        if not has_valid_expect:
            errors.append(
                f"Test `{test_fn.name}` must contain at least one valid Playwright `expect(...).to_*` assertion."
            )

    return errors


def validate_generated_code(
    payload: CodeArtifactPayload,
    frozen_elements: list[dict[str, object]],
    expected_test_ids: list[str],
    previous_code: CodeArtifactPayload | None = None,
    *,
    strict_assertions: bool = False,
) -> ValidationReport:
    """Run all 4 validation layers plus Assertion Integrity Audit when revising/repairing."""
    pom_tree, pom_syntax_errors = validate_python_syntax(
        payload.page_object_code,
        payload.page_object_filename,
    )
    spec_tree, spec_syntax_errors = validate_python_syntax(
        payload.test_spec_code,
        payload.test_spec_filename,
    )
    syntax_errors = pom_syntax_errors + spec_syntax_errors
    if syntax_errors or pom_tree is None or spec_tree is None:
        return ValidationReport(
            passed=False,
            syntax_ok=False,
            security_ok=False,
            pom_structure_ok=False,
            locators_verified=False,
            assertions_intact=True,
            errors=syntax_errors,
            warnings=[],
            locator_checks=[],
        )

    allowed_local_modules = _resolve_allowed_local_modules(payload.page_object_filename)
    security_errors = (
        validate_artifact_filenames(payload)
        + validate_ast_security(
            pom_tree,
            payload.page_object_filename,
            allowed_local_modules=set(),
        )
        + validate_ast_security(
            spec_tree,
            payload.test_spec_filename,
            allowed_local_modules=allowed_local_modules,
        )
    )
    security_ok = len(security_errors) == 0

    pom_errors = validate_pom_structure(pom_tree, spec_tree, expected_test_ids)
    pom_structure_ok = len(pom_errors) == 0

    locators_verified, locator_checks, locator_errors = verify_pom_locators(
        payload,
        frozen_elements,
    )
    if previous_code is not None and strict_assertions:
        dropped_props = sorted(set(previous_code.element_bindings) - set(payload.element_bindings))
        if dropped_props:
            locator_errors.append(
                "Maintenance repair dropped existing Page Object locator binding(s): "
                + ", ".join(dropped_props)
                + "."
            )
            locators_verified = False

    warnings: list[str] = []
    assertion_errors: list[str] = []
    assertions_intact = True
    if previous_code is not None:
        assertions_intact, audit_findings = audit_assertion_integrity(
            previous_code.test_spec_code,
            payload.test_spec_code,
            strict_literals=strict_assertions,
        )
        if not assertions_intact:
            assertion_errors.extend(audit_findings)
    else:
        fresh_bypass_findings = find_spec_bypasses(spec_tree)
        if fresh_bypass_findings:
            assertions_intact = False
            assertion_errors.extend(fresh_bypass_findings)

    all_errors = security_errors + pom_errors + locator_errors + assertion_errors
    passed = (
        syntax_ok_flag(pom_tree, spec_tree)
        and security_ok
        and pom_structure_ok
        and locators_verified
        and assertions_intact
    )
    return ValidationReport(
        passed=passed,
        syntax_ok=True,
        security_ok=security_ok,
        pom_structure_ok=pom_structure_ok,
        locators_verified=locators_verified,
        assertions_intact=assertions_intact,
        errors=all_errors,
        warnings=warnings,
        locator_checks=locator_checks,
    )


def syntax_ok_flag(pom_tree: ast.Module | None, spec_tree: ast.Module | None) -> bool:
    return pom_tree is not None and spec_tree is not None
