"""Server-bound read-only tool registry for Planner and Coder agents.

Every tool is bound to an immutable server-validated `ToolContext` (never trusting
session IDs, inspection IDs, or filesystem paths supplied by model output) and
governed by strict role allowlists plus a hard per-turn hop cap (`MAX_TOOL_HOPS = 3`).

Owner: Member 1 (Artificial Intelligence, Agents & Validators Lead)
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from backend.app.agents.locator_registry import build_verified_locator_registry
from backend.app.agents.providers import AgentRole


MAX_TOOL_HOPS = 3

PLANNER_ALLOWED_TOOLS = frozenset({
    "get_selected_elements",
    "get_inspection_summary",
})
CODER_ALLOWED_TOOLS = frozenset({
    "get_selected_elements",
    "get_verified_locator_map",
    "get_latest_execution_result",
})


class ToolAccessError(PermissionError):
    """Raised when an agent requests an unknown, disallowed, or illegally parameterized tool."""


class ToolLimitError(RuntimeError):
    """Raised when an agent exceeds the per-turn tool-call hop budget."""


@dataclass(frozen=True)
class ToolContext:
    """Immutable server-validated scope bound to every read-only agent tool."""

    session_id: str
    inspection_id: str
    url: str
    captured_at: str
    frozen_elements: tuple[dict[str, object], ...]
    selected_element_ids: tuple[str, ...]
    has_newer_inspection: bool = False
    latest_execution_result: dict[str, object] | None = None


@dataclass(frozen=True)
class ToolAuditEntry:
    hop: int
    agent_role: AgentRole
    tool_name: str
    status: str


@dataclass
class ScopedToolDispatcher:
    """Executes allowlisted, zero-side-effect evidence tools within strict hop & role limits."""

    context: ToolContext
    agent_role: AgentRole
    max_hops: int = MAX_TOOL_HOPS
    hops_used: int = 0
    audit_log: list[ToolAuditEntry] = field(default_factory=list)

    def _allowed_tools(self) -> frozenset[str]:
        return CODER_ALLOWED_TOOLS if self.agent_role == "coder" else PLANNER_ALLOWED_TOOLS

    def _handlers(self) -> dict[str, Callable[[], dict[str, object]]]:
        return {
            "get_selected_elements": self._get_selected_elements,
            "get_inspection_summary": self._get_inspection_summary,
            "get_verified_locator_map": self._get_verified_locator_map,
            "get_latest_execution_result": self._get_latest_execution_result,
        }

    def available_tool_names(self) -> list[str]:
        return sorted(self._allowed_tools())

    def call(
        self,
        tool_name: str,
        arguments: dict[str, object] | None = None,
    ) -> dict[str, object]:
        """Validate role allowlist, arguments, and hop budget, then execute a read-only tool."""
        cleaned_name = tool_name.strip()
        if cleaned_name not in self._allowed_tools():
            self.audit_log.append(ToolAuditEntry(self.hops_used + 1, self.agent_role, cleaned_name, "denied"))
            raise ToolAccessError(
                f"Tool {cleaned_name!r} is not allowed for agent role {self.agent_role!r}."
            )

        if arguments:
            self.audit_log.append(ToolAuditEntry(self.hops_used + 1, self.agent_role, cleaned_name, "bad_args"))
            raise ToolAccessError(
                f"Tool {cleaned_name!r} takes no model-supplied arguments; scope is bound server-side."
            )

        if self.hops_used >= self.max_hops:
            self.audit_log.append(ToolAuditEntry(self.hops_used + 1, self.agent_role, cleaned_name, "limit_exceeded"))
            raise ToolLimitError(
                f"Agent {self.agent_role!r} exceeded the maximum tool call limit ({self.max_hops})."
            )

        self.hops_used += 1
        result = self._handlers()[cleaned_name]()
        self.audit_log.append(ToolAuditEntry(self.hops_used, self.agent_role, cleaned_name, "ok"))
        return result

    def _get_selected_elements(self) -> dict[str, object]:
        selected_set = set(self.context.selected_element_ids)
        selected = [
            el for el in self.context.frozen_elements if str(el.get("element_id")) in selected_set
        ]
        return {
            "inspection_id": self.context.inspection_id,
            "selected_count": len(selected),
            "elements": selected,
        }

    def _get_inspection_summary(self) -> dict[str, object]:
        return {
            "inspection_id": self.context.inspection_id,
            "url": self.context.url,
            "captured_at": self.context.captured_at,
            "observed_count": len(self.context.frozen_elements),
            "selected_count": len(self.context.selected_element_ids),
            "has_newer_inspection": self.context.has_newer_inspection,
        }

    def _get_verified_locator_map(self) -> dict[str, object]:
        registry = build_verified_locator_registry(
            list(self.context.frozen_elements),
            selected_ids=list(self.context.selected_element_ids),
        )
        return {
            "inspection_id": self.context.inspection_id,
            "verified_locator_registry": registry,
        }

    def _get_latest_execution_result(self) -> dict[str, object]:
        if self.context.latest_execution_result is None:
            return {"status": "no_runs_available"}
        return {"status": "ok", "execution": self.context.latest_execution_result}
