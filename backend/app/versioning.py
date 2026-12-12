"""Artifact versioning, canonical text rendering, diffing, and restore helpers.

Owner: Member 3 (Storage, Versioning, APIs & Documentation Lead)

TODO(Member 3):
- Implement canonical_text rendering for both `test_plan` (formatted Markdown) and
  `playwright_code` (clearly separated Page Object + Test Spec blocks) so diffs are
  human-readable and stable across versions.
- Implement `compute_artifact_diff()` using `difflib.unified_diff` + structured `DiffLine`
  entries with accurate old/new line numbers for the React diff viewer.
- Implement `prepare_restored_artifact()` to copy content from an earlier version into a
  brand-new head version with `source_action="restored"`, `restored_from_version_id`, and
  `approval_status="pending_review"` (never overwriting history and always resetting approval).
"""

import difflib

from backend.app.schemas.artifacts import ArtifactDiffResponse, ArtifactType, DiffLine


def render_canonical_text(artifact_type: ArtifactType, content: dict[str, object]) -> str:
    """Render structured artifact content into deterministic line-diffable text."""
    # TODO(Member 3): Format test_plan as stable Markdown and playwright_code as
    # clearly delimited Page Object + Test Spec Python sections.
    raise NotImplementedError("TODO(Member 3): implement render_canonical_text")


def compute_artifact_diff(
    artifact_type: ArtifactType,
    from_version: int,
    from_text: str,
    to_version: int,
    to_text: str,
) -> ArtifactDiffResponse:
    """Compute unified text diff and structured line hunks between two versions."""
    # TODO(Member 3): Populate `DiffLine` entries with old_line_no / new_line_no for the UI.
    unified = "".join(
        difflib.unified_diff(
            from_text.splitlines(keepends=True),
            to_text.splitlines(keepends=True),
            fromfile=f"{artifact_type}_v{from_version}",
            tofile=f"{artifact_type}_v{to_version}",
        )
    )
    return ArtifactDiffResponse(
        artifact_type=artifact_type,
        from_version=from_version,
        to_version=to_version,
        unified_diff=unified,
        lines=[
            # TODO(Member 3): Replace placeholder line mapping with full hunk line-number parsing.
            DiffLine(kind="context", text=line)
            for line in unified.splitlines()
        ],
    )
