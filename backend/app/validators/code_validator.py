"""4-layer pre-execution static validator for AI-generated Playwright Python POM code.

Owner: Member 1 (Artificial Intelligence, Agents & Validators Lead)
"""

import ast

from backend.app.schemas.artifacts import CodeArtifactPayload, ValidationReport
from backend.app.validators.assertion_auditor import audit_assertion_integrity
from backend.app.validators.locator_verifier import verify_pom_locators


ALLOWED_IMPORT_ROOTS = frozenset({"playwright", "pytest", "re", "typing"})
BLOCKED_CALL_NAMES = frozenset({"eval", "exec", "compile", "open", "__import__", "input"})
BLOCKED_ATTRIBUTES = frozenset({
    "system",
    "popen",
    "spawn",
    "subprocess",
    "shutil",
    "pathlib",
    "__subclasses__",
    "__globals__",
    "__builtins__",
    "sleep",
})


def validate_python_syntax(code: str, filename: str) -> tuple[ast.Module | None, list[str]]:
    """Layer 1: Parse Python code via `ast.parse` and report exact syntax errors."""
    try:
        return ast.parse(code, filename=filename), []
    except SyntaxError as error:
        return None, [f"{filename}:{error.lineno}: SyntaxError: {error.msg}"]


def validate_ast_security(
    tree: ast.Module,
    filename: str,
    allowed_local_modules: set[str] | None = None,
) -> list[str]:
    """Layer 2: Enforce strict AST import, builtin call, and attribute allowlist.

    TODO(Member 1):
    - Walk `tree` using an `ast.NodeVisitor`.
    - Reject any `Import` / `ImportFrom` outside `ALLOWED_IMPORT_ROOTS | allowed_local_modules`.
    - Reject calls to `BLOCKED_CALL_NAMES` and attribute accesses in `BLOCKED_ATTRIBUTES`.
    - Reject direct `time.sleep(...)` calls in favor of Playwright web-first waits/assertions.
    """
    raise NotImplementedError("TODO(Member 1): implement validate_ast_security")


def validate_pom_structure(
    pom_tree: ast.Module,
    spec_tree: ast.Module,
    expected_test_ids: list[str],
) -> list[str]:
    """Layer 3: Verify POM separation, test coverage, and meaningful Playwright assertions.

    TODO(Member 1):
    - Confirm `pom_tree` defines at least one Page Object class with `__init__(self, page: Page)`
      and contains no `def test_*` functions.
    - Confirm `spec_tree` defines test functions covering `expected_test_ids`, instantiates
      the Page Object, avoids raw `page.locator(...)` calls directly inside test functions,
      and contains real `expect(...)` assertions (reject tautologies like `assert True`).
    """
    raise NotImplementedError("TODO(Member 1): implement validate_pom_structure")


def validate_generated_code(
    payload: CodeArtifactPayload,
    frozen_elements: list[dict[str, object]],
    expected_test_ids: list[str],
    previous_code: CodeArtifactPayload | None = None,
) -> ValidationReport:
    """Run all 4 validation layers plus Assertion Integrity Audit when revising/repairing.

    TODO(Member 1):
    - Run `validate_python_syntax` on both `page_object_code` and `test_spec_code`.
    - Run `validate_ast_security` allowing the spec to import only the POM module stem.
    - Run `validate_pom_structure` and `verify_pom_locators`.
    - When `previous_code` is provided, run `audit_assertion_integrity` and flag warnings/errors.
    """
    _ = (
        payload,
        frozen_elements,
        expected_test_ids,
        previous_code,
        verify_pom_locators,
        audit_assertion_integrity,
    )
    raise NotImplementedError("TODO(Member 1): implement validate_generated_code")
