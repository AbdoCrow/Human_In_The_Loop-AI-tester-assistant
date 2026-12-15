"""Artifact versioning: canonical text rendering, line-numbered diffs, and restore.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)

Pure functions only: no database access. Routes combine these with
`SessionRepository` so the storage layer never depends on presentation logic.
"""

import copy
import difflib

from backend.app.schemas.artifacts import (
    ArtifactDiffResponse,
    ArtifactType,
    ArtifactVersionDetail,
    DiffLine,
)


DEFAULT_CONTEXT_LINES = 3
_NONE = "_none_"


# Canonical text

def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _text(value: object) -> str:
    return _normalize_newlines(str(value)).strip() if value is not None else ""


def _bullets(items: object) -> list[str]:
    values = [_text(item) for item in (items or []) if _text(item)]
    return [f"- {value}" for value in values] or [_NONE]


def _render_test_plan(content: dict[str, object]) -> str:
    evidence = content.get("evidence_summary") or {}
    lines = [
        "# Test Plan",
        "",
        f"URL: {_text(content.get('url')) or _NONE}",
        f"Testing goal: {_text(content.get('testing_goal')) or _NONE}",
        f"Elements in scope: {', '.join(sorted(map(str, content.get('element_ids') or []))) or _NONE}",
        "",
        "## Evidence",
        "",
        "### Observed UI facts",
        *_bullets(evidence.get("observed_facts")),
        "",
        "### Confirmed business rules",
        *_bullets(evidence.get("confirmed_business_rules")),
        "",
        "### Assumptions",
        *_bullets(evidence.get("explicit_assumptions")),
    ]

    cases = sorted(content.get("test_cases") or [], key=lambda case: str(case.get("test_id", "")))
    for case in cases:
        lines += [
            "",
            f"## {_text(case.get('test_id'))}: {_text(case.get('title'))}",
            "",
            f"- Type: {_text(case.get('type')) or _NONE}",
            f"- Priority: {_text(case.get('priority')) or _NONE}",
            f"- Elements: {', '.join(map(str, case.get('element_ids') or [])) or _NONE}",
            f"- Objective: {_text(case.get('objective')) or _NONE}",
            "",
            "### Preconditions",
            *_bullets(case.get("preconditions")),
            "",
            "### Test data",
            *_bullets(case.get("test_data")),
            "",
            "### Steps",
        ]
        steps = case.get("steps") or []
        if not steps:
            lines.append(_NONE)
        for number, step in enumerate(steps, start=1):
            element = f" [{step['element_id']}]" if step.get("element_id") else ""
            lines.append(f"{number}. {_text(step.get('action'))}{element}")
            lines.append(f"   Expected: {_text(step.get('expected_result'))}")
        lines += [
            "",
            "### Final expected result",
            _text(case.get("final_expected_result")) or _NONE,
        ]

    return "\n".join(lines) + "\n"


def _code_block(code: object) -> list[str]:
    body = _normalize_newlines(str(code or "")).rstrip("\n")
    return body.split("\n") if body else [_NONE]


def _render_playwright_code(content: dict[str, object]) -> str:
    bindings = content.get("element_bindings") or {}
    lines = [
        f"# ===== Page Object: {content.get('page_object_filename', '')} =====",
        *_code_block(content.get("page_object_code")),
        "",
        f"# ===== Test Spec: {content.get('test_spec_filename', '')} =====",
        *_code_block(content.get("test_spec_code")),
        "",
        "# ===== Element bindings =====",
        *([f"# {name} -> {bindings[name]}" for name in sorted(bindings)] or [f"# {_NONE}"]),
    ]
    return "\n".join(lines) + "\n"


def render_canonical_text(artifact_type: ArtifactType, content: dict[str, object]) -> str:
    """Render structured artifact content into deterministic, line-diffable text."""
    if artifact_type == "test_plan":
        return _render_test_plan(content)
    if artifact_type == "playwright_code":
        return _render_playwright_code(content)
    raise ValueError(f"Unknown artifact type: {artifact_type!r}")



_EVIDENCE_KEYS = ("observed_facts", "confirmed_business_rules", "explicit_assumptions")


def build_test_plan_content(workflow: dict[str, object]) -> dict[str, object]:
    """Freeze the approved part of an assistant workflow into `test_plan` content."""
    approved_ids = list(workflow.get("approved_ids") or [])
    if not approved_ids:
        raise ValueError("A test plan version needs at least one approved test case.")

    cases_by_id = {case["test_id"]: case for case in workflow.get("cases") or []}
    missing = [test_id for test_id in approved_ids if test_id not in cases_by_id]
    if missing:
        raise ValueError(f"Approved test IDs not found in the draft: {', '.join(missing)}")

    context = workflow.get("context") or {}
    evidence = workflow.get("evidence_summary") or {}
    return {
        "url": context.get("url"),
        "testing_goal": context.get("testing_goal"),
        "element_ids": sorted({element["element_id"] for element in context.get("elements") or []}),
        "evidence_summary": {key: list(evidence.get(key) or []) for key in _EVIDENCE_KEYS},
        "test_cases": [copy.deepcopy(cases_by_id[test_id]) for test_id in approved_ids],
    }


# Diff

def compute_artifact_diff(
    artifact_type: ArtifactType,
    from_version: int,
    from_text: str,
    to_version: int,
    to_text: str,
    *,
    context_lines: int | None = DEFAULT_CONTEXT_LINES,
) -> ArtifactDiffResponse:
    """Unified diff text plus structured lines with old/new line numbers.

    `context_lines=None` returns every line (for side-by-side viewers).
    """
    old = _normalize_newlines(from_text).splitlines()
    new = _normalize_newlines(to_text).splitlines()
    context = max(len(old), len(new)) if context_lines is None else max(0, context_lines)

    unified_lines = list(
        difflib.unified_diff(
            old,
            new,
            fromfile=f"{artifact_type}_v{from_version}",
            tofile=f"{artifact_type}_v{to_version}",
            n=context,
            lineterm="",
        )
    )

    lines: list[DiffLine] = []
    # Same grouping unified_diff uses internally, so `lines` matches `unified_diff`.
    for group in difflib.SequenceMatcher(None, old, new).get_grouped_opcodes(context):
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                for offset in range(i2 - i1):
                    lines.append(DiffLine(
                        kind="context",
                        old_line_no=i1 + offset + 1,
                        new_line_no=j1 + offset + 1,
                        text=old[i1 + offset],
                    ))
                continue
            if tag in ("replace", "delete"):
                for index in range(i1, i2):
                    lines.append(DiffLine(kind="removed", old_line_no=index + 1, text=old[index]))
            if tag in ("replace", "insert"):
                for index in range(j1, j2):
                    lines.append(DiffLine(kind="added", new_line_no=index + 1, text=new[index]))

    return ArtifactDiffResponse(
        artifact_type=artifact_type,
        from_version=from_version,
        to_version=to_version,
        unified_diff="\n".join(unified_lines) + ("\n" if unified_lines else ""),
        lines=lines,
    )


def unified_text_diff(
    from_text: str,
    to_text: str,
    *,
    from_label: str,
    to_label: str,
    context_lines: int = DEFAULT_CONTEXT_LINES,
) -> str:
    """Plain unified diff with custom labels (e.g. current version vs. proposed repair)."""
    lines = list(
        difflib.unified_diff(
            _normalize_newlines(from_text).splitlines(),
            _normalize_newlines(to_text).splitlines(),
            fromfile=from_label,
            tofile=to_label,
            n=max(0, context_lines),
            lineterm="",
        )
    )
    return "\n".join(lines) + ("\n" if lines else "")


# Restore

def prepare_restored_artifact(
    source: ArtifactVersionDetail,
    head: ArtifactVersionDetail | None,
) -> dict[str, object]:
    """Build `create_artifact_version` kwargs for a non-destructive restore.

    The restored copy becomes a brand-new head version that always needs a fresh
    approval. History is never modified.
    """
    if head is not None and head.artifact_type != source.artifact_type:
        raise ValueError("Head and source versions must be the same artifact type.")
    if head is not None and head.suite_id != source.suite_id:
        raise ValueError("Head and source versions must belong to the same test suite.")
    if head is not None and head.version_id == source.version_id:
        raise ValueError(f"Version {source.version_number} is already the current version.")

    content = copy.deepcopy(source.content)
    return {
        "artifact_type": source.artifact_type,
        "suite_id": source.suite_id,
        "inspection_id": source.inspection_id,
        # Same frozen evidence, so the copied validation report still applies.
        "snapshot_id": source.snapshot_id,
        "source_action": "restored",
        "content": content,
        "canonical_text": render_canonical_text(source.artifact_type, content),
        "validation": source.validation.model_copy(deep=True) if source.validation else None,
        "approval_status": "pending_review",
        "parent_version_id": head.version_id if head else None,
        "restored_from_version_id": source.version_id,
    }