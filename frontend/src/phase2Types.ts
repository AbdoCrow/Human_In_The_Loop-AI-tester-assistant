/**
 * Shared Phase 2 TypeScript contracts mirroring backend schemas
 * (`artifacts.py`, `execution.py`, `maintenance.py`).
 *
 * Owner: Member 4 (Frontend User Interface, Diff/Telemetry & End-to-End Testing Lead)
 */

export type ArtifactType = 'test_plan' | 'playwright_code'
export type ApprovalStatus = 'pending_review' | 'approved' | 'rejected'
export type SourceAction =
  | 'ai_generated'
  | 'human_edit'
  | 'feedback_revision'
  | 'maintenance_repair'
  | 'restored'

export interface LocatorCheckResult {
  property_name: string
  element_id: string | null
  locator_expression: string
  status: 'verified_unique' | 'live_checked' | 'missing' | 'non_unique' | 'unverified'
  match_count: number | null
  detail: string | null
}

export interface ValidationReport {
  passed: boolean
  syntax_ok: boolean
  security_ok: boolean
  pom_structure_ok: boolean
  locators_verified: boolean
  assertions_intact: boolean
  errors: string[]
  warnings: string[]
  locator_checks: LocatorCheckResult[]
}

export interface CodeArtifactPayload {
  page_object_filename: string
  page_object_code: string
  test_spec_filename: string
  test_spec_code: string
  element_bindings: Record<string, string>
  change_summary: string | null
}

/** One testing goal on one page; version numbers never cross suites. */
export interface SuiteSummary {
  suite_id: string
  session_id: string
  name: string
  testing_goal: string | null
  url: string | null
  created_at: string
  latest_plan_version: number | null
  latest_code_version: number | null
  version_count: number
}

export interface ArtifactVersionSummary {
  version_id: string
  session_id: string
  suite_id: string
  inspection_id: string
  snapshot_id: string | null
  artifact_type: ArtifactType
  version_number: number
  parent_version_id: string | null
  restored_from_version_id: string | null
  source_action: SourceAction
  approval_status: ApprovalStatus
  approved_at: string | null
  created_at: string
}

export interface ArtifactVersionDetail extends ArtifactVersionSummary {
  validation: ValidationReport | null
  content: Record<string, unknown>
  canonical_text: string
}

export interface DiffLine {
  kind: 'context' | 'added' | 'removed'
  old_line_no: number | null
  new_line_no: number | null
  text: string
}

export interface ArtifactDiffResponse {
  artifact_type: ArtifactType
  from_version: number
  to_version: number
  unified_diff: string
  lines: DiffLine[]
}

export type ExecutionStatus = 'passed' | 'failed' | 'error' | 'timeout'
export type CaseExecutionStatus = 'passed' | 'failed' | 'error' | 'skipped'

export interface ExecutionCaseResult {
  test_id: string
  title: string
  status: CaseExecutionStatus
  duration_ms: number
  error_message: string | null
  traceback: string | null
  screenshot_base64: string | null
}

export interface ExecutionRunSummary {
  run_id: string
  session_id: string
  code_version_id: string
  target_url: string
  status: ExecutionStatus
  started_at: string
  finished_at: string | null
  execution_duration_ms: number
  passed_count: number
  failed_count: number
  total_count: number
}

export interface ExecutionRunDetail extends ExecutionRunSummary {
  stdout: string
  stderr: string
  blocked_origins: string[]
  cases: ExecutionCaseResult[]
}

export type LocatorChangeStatus =
  | 'unchanged'
  | 'locator_changed_clear'
  | 'ambiguous'
  | 'removed'

export type MaintenanceReportStatus =
  | 'clean'
  | 'clarification_required'
  | 'proposal_ready'
  | 'applied'
  | 'rejected'

export interface CandidateEvidence {
  rescan_element_id: string
  label: string
  role: string | null
  locator_strategy: Record<string, unknown> | null
  python_locator: string | null
  match_count: number
  total_score: number
  signal_scores: Record<string, number>
  evidence_notes: string[]
}

export interface LocatorDiffItem {
  baseline_element_id: string
  pom_property_name: string
  old_label: string
  old_locator: string
  affected_test_ids: string[]
  status: LocatorChangeStatus
  recommended_candidate: CandidateEvidence | null
  candidates: CandidateEvidence[]
  score_margin: number | null
  explanation: string | null
}

export interface MaintenanceReportResponse {
  report_id: string
  session_id: string
  baseline_snapshot_id: string
  rescan_inspection_id: string
  code_version_id: string
  status: MaintenanceReportStatus
  created_at: string
  diff_items: LocatorDiffItem[]
  clarification_question: string | null
  proposed_code: CodeArtifactPayload | null
  proposed_validation: ValidationReport | null
  proposed_unified_diff: string | null
  applied_code_version_id: string | null
}

export interface CodeEditPayload {
  page_object_code: string
  test_spec_code: string
  element_bindings?: Record<string, string>
}

// ─── Model & execution telemetry (`GET /sessions/{id}/usage`) ────────────────

export interface ModelCallRecord {
  call_id: number
  session_id: string
  inspection_id: string | null
  model: string
  provider: string | null
  setup: string | null
  purpose: string | null
  agent_role: string | null
  artifact_version_id: string | null
  element_ids: string[]
  prompt_tokens: number | null
  completion_tokens: number | null
  total_tokens: number | null
  tokens_estimated: boolean
  reused: boolean
  /** Model time only; never includes browser or test execution time. */
  response_time_ms: number
  created_at: string
}

export interface ModelUsageSummary {
  call_count: number
  fresh_call_count: number
  reused_call_count: number
  total_tokens: number | null
  tokens_estimated: boolean
  average_response_time_ms: number | null
  average_total_tokens: number | null
}

/** Browser/test execution timing only. Never blended with model response time. */
export interface ExecutionTelemetrySummary {
  run_count: number
  passed_run_count: number
  failed_run_count: number
  error_run_count: number
  timeout_run_count: number
  total_case_count: number
  total_execution_duration_ms: number
  average_execution_duration_ms: number | null
  max_execution_duration_ms: number | null
}

export interface UsageResponse {
  summary: ModelUsageSummary
  calls: ModelCallRecord[]
  summary_by_agent_role: Record<string, ModelUsageSummary>
  /** `null` if the backend omits it (then it is computed from runs instead). */
  execution: ExecutionTelemetrySummary | null
}
