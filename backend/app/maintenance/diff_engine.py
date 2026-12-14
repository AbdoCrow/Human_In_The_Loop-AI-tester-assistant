"""Deterministic multi-signal DOM fingerprint diff engine with ambiguity margin gate.

Owner: Member 2 (Browser Runner, Sandbox & Maintenance Engine Lead)
"""

import difflib
import math
import re

from backend.app.agents.locator_registry import (
    LocatorRegistryError,
    canonicalize_python_locator,
    extract_locator_strategy,
    render_python_locator,
)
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

# Attributes compared for the attribute-overlap signal, excluding bulky/volatile ones.
_ATTR_KEYS = ("data-testid", "data-test", "data-qa", "id", "name", "aria-label", "placeholder", "type", "href")
_EXACT_ATTR_KEYS = frozenset({"type"})

# Reference diagonal (px) used to normalize bounding-box center distance.
_SPATIAL_DIAGONAL = 1600.0

_TOKEN_SPLIT = re.compile(r"[^a-z0-9]+")


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _normalize_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.lower().split())


def _tokens(value: object) -> set[str]:
    return {token for token in _TOKEN_SPLIT.split(str(value).lower()) if token}


def _overlap_coefficient(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / min(len(left), len(right))


def _attributes(element: dict[str, object]) -> dict[str, str]:
    fingerprint = element.get("fingerprint")
    attributes = fingerprint.get("attributes") if isinstance(fingerprint, dict) else None
    if not isinstance(attributes, dict):
        return {}
    return {str(key): str(value) for key, value in attributes.items() if value is not None}


def _accessible_text(element: dict[str, object]) -> str:
    fingerprint = element.get("fingerprint") if isinstance(element.get("fingerprint"), dict) else {}
    for source in (fingerprint.get("accessible_name"), fingerprint.get("text"), element.get("label")):
        normalized = _normalize_text(source)
        if normalized:
            return normalized
    return ""


def _tag(element: dict[str, object]) -> str | None:
    fingerprint = element.get("fingerprint")
    if isinstance(fingerprint, dict) and fingerprint.get("tag"):
        return str(fingerprint["tag"])
    return None


def _ancestor_path(element: dict[str, object]) -> list[str]:
    fingerprint = element.get("fingerprint")
    path = fingerprint.get("ancestor_path") if isinstance(fingerprint, dict) else None
    return [str(item) for item in path] if isinstance(path, list) else []


def _match_count(element: dict[str, object]) -> int:
    value = element.get("match_count")
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(value, 0)


def _attr_score(baseline: dict[str, str], rescan: dict[str, str]) -> float:
    present = [key for key in _ATTR_KEYS if baseline.get(key)]
    if not present:
        return 0.0
    sims: list[float] = []
    for key in present:
        a = baseline[key]
        b = rescan.get(key)
        if b is None:
            sims.append(0.0)
        elif key in _EXACT_ATTR_KEYS:
            sims.append(1.0 if a == b else 0.0)
        elif a == b:
            sims.append(1.0)
        else:
            overlap = _overlap_coefficient(_tokens(a), _tokens(b))
            sequence = difflib.SequenceMatcher(None, _normalize_text(a), _normalize_text(b)).ratio()
            sims.append(0.6 * overlap + 0.4 * sequence)
    return sum(sims) / len(sims)


def _text_score(baseline: str, rescan: str) -> float:
    if not baseline and not rescan:
        return 0.5
    if not baseline or not rescan:
        return 0.2
    return difflib.SequenceMatcher(None, baseline, rescan).ratio()


def _role_tag_score(role_b: object, tag_b: object, role_r: object, tag_r: object) -> float:
    role_match = bool(role_b) and role_b == role_r
    tag_match = bool(tag_b) and tag_b == tag_r
    if role_match and tag_match:
        return 1.0
    if role_match or tag_match:
        return 0.5
    return 0.0


def _lcs_ratio(left: list[str], right: list[str]) -> float:
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    rows, cols = len(left), len(right)
    table = [[0] * (cols + 1) for _ in range(rows + 1)]
    for i in range(rows):
        for j in range(cols):
            if left[i] == right[j]:
                table[i + 1][j + 1] = table[i][j] + 1
            else:
                table[i + 1][j + 1] = max(table[i][j + 1], table[i + 1][j])
    return 2 * table[rows][cols] / (rows + cols)


def _center(box: object) -> tuple[float, float] | None:
    if not isinstance(box, dict):
        return None
    try:
        return (float(box["x"]) + float(box["width"]) / 2, float(box["y"]) + float(box["height"]) / 2)
    except (KeyError, TypeError, ValueError):
        return None


def _spatial_score(box_b: object, box_r: object) -> float:
    center_b = _center(box_b)
    center_r = _center(box_r)
    if center_b is None or center_r is None:
        return 0.5
    distance = math.hypot(center_b[0] - center_r[0], center_b[1] - center_r[1])
    return 1.0 - min(1.0, distance / _SPATIAL_DIAGONAL)


def _python_locator(element: dict[str, object]) -> str | None:
    strategy = extract_locator_strategy(element)
    if strategy is None:
        return None
    try:
        return render_python_locator(strategy)
    except LocatorRegistryError:
        return None


def _canonical_locator(element: dict[str, object]) -> str | None:
    rendered = _python_locator(element)
    if rendered is None:
        return None
    try:
        return canonicalize_python_locator(rendered)
    except LocatorRegistryError:
        return None


def _evidence_notes(
    baseline: dict[str, object],
    rescan: dict[str, object],
    signals: dict[str, float],
) -> list[str]:
    notes: list[str] = []
    attrs_b, attrs_r = _attributes(baseline), _attributes(rescan)
    for key in ("data-testid", "id", "name"):
        old, new = attrs_b.get(key), attrs_r.get(key)
        if old and new and old != new:
            notes.append(f"{key}: {old} -> {new}")
        elif old and old == new:
            notes.append(f"{key} unchanged: {old}")
    text_b, text_r = _accessible_text(baseline), _accessible_text(rescan)
    if text_b or text_r:
        notes.append(
            f"text unchanged: {text_b}" if text_b and text_b == text_r else f"text: {text_b!r} -> {text_r!r}"
        )
    notes.append(f"role/tag match {signals['role_tag']:.2f}; DOM path {signals['dom_path']:.0%} stable")
    return notes


def score_candidate(
    baseline_element: dict[str, object],
    rescan_element: dict[str, object],
) -> CandidateEvidence:
    """Compute weighted similarity across attributes, text, role/tag, DOM path, and layout."""
    attr = _attr_score(_attributes(baseline_element), _attributes(rescan_element))
    text = _text_score(_accessible_text(baseline_element), _accessible_text(rescan_element))
    role_tag = _role_tag_score(
        baseline_element.get("role"), _tag(baseline_element),
        rescan_element.get("role"), _tag(rescan_element),
    )
    dom_path = _lcs_ratio(_ancestor_path(baseline_element), _ancestor_path(rescan_element))
    spatial = _spatial_score(baseline_element.get("bounding_box"), rescan_element.get("bounding_box"))

    signals = {
        "attr": round(attr, 4),
        "text": round(text, 4),
        "role_tag": round(role_tag, 4),
        "dom_path": round(dom_path, 4),
        "spatial": round(spatial, 4),
    }
    total = _clamp01(
        WEIGHT_ATTR * attr
        + WEIGHT_TEXT * text
        + WEIGHT_ROLE_TAG * role_tag
        + WEIGHT_DOM_PATH * dom_path
        + WEIGHT_SPATIAL * spatial
    )

    return CandidateEvidence(
        rescan_element_id=str(rescan_element.get("element_id") or ""),
        label=str(rescan_element.get("label") or rescan_element.get("element_id") or ""),
        role=rescan_element.get("role"),
        locator_strategy=extract_locator_strategy(rescan_element),
        python_locator=_python_locator(rescan_element),
        match_count=_match_count(rescan_element),
        total_score=round(total, 4),
        signal_scores=signals,
        evidence_notes=_evidence_notes(baseline_element, rescan_element, signals),
    )


def _unchanged_candidate(rescan_element: dict[str, object]) -> CandidateEvidence:
    return CandidateEvidence(
        rescan_element_id=str(rescan_element.get("element_id") or ""),
        label=str(rescan_element.get("label") or rescan_element.get("element_id") or ""),
        role=rescan_element.get("role"),
        locator_strategy=extract_locator_strategy(rescan_element),
        python_locator=_python_locator(rescan_element),
        match_count=_match_count(rescan_element),
        total_score=1.0,
        signal_scores={"attr": 1.0, "text": 1.0, "role_tag": 1.0, "dom_path": 1.0, "spatial": 1.0},
        evidence_notes=["Locator still uniquely matches the rescanned page."],
    )


def diff_inspections(
    *,
    baseline_elements: list[dict[str, object]],
    rescan_elements: list[dict[str, object]],
    element_bindings: dict[str, str],
    affected_tests_by_element: dict[str, list[str]],
) -> list[LocatorDiffItem]:
    """Compare every POM-bound baseline element against a rescanned page inspection."""
    baseline_by_id = {
        str(element.get("element_id")): element
        for element in baseline_elements
        if element.get("element_id")
    }
    rescan_canon = [(_canonical_locator(element), element) for element in rescan_elements]

    diff_items: list[LocatorDiffItem] = []
    for pom_property_name, baseline_id in element_bindings.items():
        baseline = baseline_by_id.get(str(baseline_id))
        affected = list(affected_tests_by_element.get(str(baseline_id), []))

        if baseline is None:
            diff_items.append(LocatorDiffItem(
                baseline_element_id=str(baseline_id),
                pom_property_name=pom_property_name,
                old_label=str(baseline_id),
                old_locator="",
                affected_test_ids=affected,
                status="removed",
                explanation="Baseline element was not found in the frozen snapshot.",
            ))
            continue

        old_label = str(baseline.get("label") or baseline_id)
        old_locator = _python_locator(baseline) or str(baseline.get("locator") or "")
        baseline_canon = _canonical_locator(baseline)

        # Fast path: the exact baseline strategy still resolves to exactly one element.
        if baseline_canon is not None:
            exact = [
                element
                for canon, element in rescan_canon
                if canon == baseline_canon and _match_count(element) == 1
            ]
            if len(exact) == 1:
                candidate = _unchanged_candidate(exact[0])
                diff_items.append(LocatorDiffItem(
                    baseline_element_id=str(baseline_id),
                    pom_property_name=pom_property_name,
                    old_label=old_label,
                    old_locator=old_locator,
                    affected_test_ids=affected,
                    status="unchanged",
                    recommended_candidate=candidate,
                    candidates=[candidate],
                    explanation="Locator still uniquely matches the rescanned page.",
                ))
                continue

        scored = sorted(
            (score_candidate(baseline, element) for element in rescan_elements),
            key=lambda candidate: candidate.total_score,
            reverse=True,
        )
        top1 = scored[0] if scored else None
        top2 = scored[1] if len(scored) > 1 else None
        margin = round(top1.total_score - (top2.total_score if top2 else 0.0), 4) if top1 else None
        ranked = [candidate for candidate in scored if candidate.total_score > 0][:5]

        if top1 is None or top1.total_score < MIN_CANDIDATE_THRESHOLD:
            best = f"{top1.total_score:.2f}" if top1 else "0.00"
            diff_items.append(LocatorDiffItem(
                baseline_element_id=str(baseline_id),
                pom_property_name=pom_property_name,
                old_label=old_label,
                old_locator=old_locator,
                affected_test_ids=affected,
                status="removed",
                candidates=ranked,
                score_margin=margin,
                explanation=f"No rescanned element resembles the original (best score {best}).",
            ))
            continue

        is_clear = (
            top1.total_score >= CLEAR_CONFIDENCE_THRESHOLD
            and margin is not None
            and margin >= AMBIGUITY_MARGIN
            and top1.match_count == 1
        )
        if is_clear:
            diff_items.append(LocatorDiffItem(
                baseline_element_id=str(baseline_id),
                pom_property_name=pom_property_name,
                old_label=old_label,
                old_locator=old_locator,
                affected_test_ids=affected,
                status="locator_changed_clear",
                recommended_candidate=top1,
                candidates=ranked,
                score_margin=margin,
                explanation=f"Unique high-confidence match (score {top1.total_score:.2f}, margin {margin:.2f}).",
            ))
            continue

        if top1.match_count != 1:
            reason = "the best candidate is not uniquely matchable"
        elif top1.total_score < CLEAR_CONFIDENCE_THRESHOLD:
            reason = f"top score {top1.total_score:.2f} is below the clear threshold {CLEAR_CONFIDENCE_THRESHOLD}"
        else:
            reason = f"top two candidates are within {AMBIGUITY_MARGIN} ({margin:.2f})"
        diff_items.append(LocatorDiffItem(
            baseline_element_id=str(baseline_id),
            pom_property_name=pom_property_name,
            old_label=old_label,
            old_locator=old_locator,
            affected_test_ids=affected,
            status="ambiguous",
            candidates=ranked,
            score_margin=margin,
            explanation=f"Tester confirmation needed: {reason}.",
        ))

    return diff_items
