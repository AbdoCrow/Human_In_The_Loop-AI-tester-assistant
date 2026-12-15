/** Display helpers shared by the Phase 2 pages (code, runs, maintenance, history). */

import type {
  ApprovalStatus,
  CaseExecutionStatus,
  ExecutionStatus,
  LocatorChangeStatus,
  MaintenanceReportStatus,
  SourceAction,
} from '../phase2Types'

export type Tone = 'neutral' | 'success' | 'danger' | 'warning' | 'info'

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong. Try again.'
}

export function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

/** "850 ms", "2.4 s", "1 min 5 s". */
export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return '—'
  if (ms < 1000) return `${Math.round(ms)} ms`
  const seconds = ms / 1000
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 2 : 1)} s`
  const minutes = Math.floor(seconds / 60)
  return `${minutes} min ${Math.round(seconds % 60)} s`
}

export function formatNumber(value: number | null | undefined): string {
  return value === null || value === undefined ? '—' : value.toLocaleString()
}

export const sourceActionLabels: Record<SourceAction, string> = {
  ai_generated: 'AI generated',
  human_edit: 'Manual edit',
  feedback_revision: 'AI revision',
  maintenance_repair: 'Maintenance repair',
  restored: 'Restored',
}

export const approvalLabels: Record<ApprovalStatus, { label: string; tone: Tone }> = {
  pending_review: { label: 'Pending review', tone: 'warning' },
  approved: { label: 'Approved', tone: 'success' },
  rejected: { label: 'Rejected', tone: 'danger' },
}

export const runStatusLabels: Record<ExecutionStatus | CaseExecutionStatus, { label: string; tone: Tone }> = {
  passed: { label: 'Passed', tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
  error: { label: 'Error', tone: 'danger' },
  timeout: { label: 'Timed out', tone: 'warning' },
  skipped: { label: 'Skipped', tone: 'neutral' },
}

export const locatorChangeLabels: Record<LocatorChangeStatus, { label: string; tone: Tone }> = {
  unchanged: { label: 'Unchanged', tone: 'success' },
  locator_changed_clear: { label: 'Changed (clear)', tone: 'info' },
  ambiguous: { label: 'Ambiguous', tone: 'warning' },
  removed: { label: 'Removed', tone: 'danger' },
}

export const maintenanceStatusLabels: Record<MaintenanceReportStatus, { label: string; tone: Tone }> = {
  clean: { label: 'No changes', tone: 'success' },
  clarification_required: { label: 'Needs your choice', tone: 'warning' },
  proposal_ready: { label: 'Repair ready for review', tone: 'info' },
  applied: { label: 'Repair applied', tone: 'success' },
  rejected: { label: 'Repair rejected', tone: 'neutral' },
}

export function scorePercent(score: number): string {
  return `${Math.round(Math.max(0, Math.min(1, score)) * 100)}%`
}
