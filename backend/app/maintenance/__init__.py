"""Phase 2 assisted maintenance: DOM fingerprint diffing and repair orchestration.

Owner: Member 2 (Browser Runner, Sandbox & Maintenance Engine Lead)
"""

from backend.app.maintenance.diff_engine import diff_inspections, score_candidate
from backend.app.maintenance.repair_service import (
    analyze_rescan_for_maintenance,
    resolve_maintenance_clarification,
)

__all__ = [
    "analyze_rescan_for_maintenance",
    "diff_inspections",
    "resolve_maintenance_clarification",
    "score_candidate",
]
