"""Deterministic multi-signal DOM fingerprint diff engine with ambiguity margin gate.

Owner: Member 2 (Browser Runner, Sandbox & Maintenance Engine Lead)
"""

from backend.app.schemas.maintenance import CandidateEvidence, LocatorDiffItem


# Multi-signal similarity weights (must sum to 1.0).
WEIGHT_ATTR = 0.30
WEIGHT_TEXT = 0.25
WEIGHT_ROLE_TAG = 0.20
WEIGHT_DOM_PATH = 0.15
WEIGHT_SPATIAL = 0.10

# Decision-margin classification thresholds.
CLEAR_CONFIDENCE_THRESHOLD = 0.72
AMBIGUITY_MARGIN = 0.12
MIN_CANDIDATE_THRESHOLD = 0.45


def score_candidate(
    baseline_element: dict[str, object],
    rescan_element: dict[str, object],
) -> CandidateEvidence:
    """Compute weighted similarity across attributes, text, role/tag, DOM path, and layout.

    TODO(Member 2):
    - `attr`: overlap across `data-testid` / `id` token stems, `name`, `aria-label`,
      `placeholder`, `type`, `href`.
    - `text`: normalized `difflib.SequenceMatcher` similarity on accessible name / visible text.
    - `role_tag`: 1.0 for exact role+tag match, 0.5 for compatible interactive role, 0.0 otherwise.
    - `dom_path`: Longest Common Subsequence ratio over `ancestor_path`.
    - `spatial`: normalized bounding-box center proximity relative to page dimensions.
    - Populate `signal_scores` and human-readable `evidence_notes`.
    """
    raise NotImplementedError("TODO(Member 2): implement score_candidate")


def diff_inspections(
    *,
    baseline_elements: list[dict[str, object]],
    rescan_elements: list[dict[str, object]],
    element_bindings: dict[str, str],
    affected_tests_by_element: dict[str, list[str]],
) -> list[LocatorDiffItem]:
    """Compare every POM-bound baseline element against a rescanned page inspection.

    TODO(Member 2):
    - If the baseline element's exact `locator_strategy` still uniquely matches (`match_count == 1`)
      in `rescan_elements`, mark `status="unchanged"`.
    - Otherwise score all rescan candidates via `score_candidate` and rank top matches:
      * `locator_changed_clear`: top1 >= CLEAR_CONFIDENCE_THRESHOLD,
        (top1 - top2) >= AMBIGUITY_MARGIN, and top1.match_count == 1.
      * `ambiguous`: top1 >= MIN_CANDIDATE_THRESHOLD but margin < AMBIGUITY_MARGIN
        or top1 < CLEAR_CONFIDENCE_THRESHOLD.
      * `removed`: no candidate reaches MIN_CANDIDATE_THRESHOLD.
    """
    raise NotImplementedError("TODO(Member 2): implement diff_inspections")
