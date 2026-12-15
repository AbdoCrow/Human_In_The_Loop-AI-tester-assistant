/**
 * Runtime validators for Phase 2 API responses. They mirror the backend
 * Pydantic schemas (`artifacts.py`, `execution.py`, `maintenance.py`) and the
 * TypeScript contracts in `phase2Types.ts`.
 *
 * Owner: Member 4 (Frontend User Interface, Diff/Telemetry & End-to-End Testing Lead)
 */

import { ApiError } from '../api/errors'
import type {
  ArtifactDiffResponse,
  ArtifactVersionDetail,
  ArtifactVersionSummary,
  CandidateEvidence,
  CodeArtifactPayload,
  DiffLine,
  ExecutionCaseResult,
  ExecutionRunDetail,
  ExecutionRunSummary,
  LocatorCheckResult,
  LocatorDiffItem,
  ExecutionTelemetrySummary,
  MaintenanceReportResponse,
  ModelCallRecord,
  ModelUsageSummary,
  SuiteSummary,
  UsageResponse,
  ValidationReport,
} from '../phase2Types'
import {
  invalid,
  isFiniteNumber,
  isRecord,
  readBoolean,
  readOptionalBoolean,
  readCount,
  readEnum,
  readId,
  readList,
  readNonNegativeNumber,
  readNumberMap,
  readOptional,
  readOptionalCount,
  readOptionalNumber,
  readOptionalText,
  readStringList,
  readStringMap,
  readText,
} from './guards'

// Allowed values: keep in sync with the union types in `phase2Types.ts`.
const ARTIFACT_TYPES = ['test_plan', 'playwright_code'] as const
const APPROVAL_STATUSES = ['pending_review', 'approved', 'rejected'] as const
const SOURCE_ACTIONS = [
  'ai_generated',
  'human_edit',
  'feedback_revision',
  'maintenance_repair',
  'restored',
] as const
const LOCATOR_CHECK_STATUSES = [
  'verified_unique',
  'live_checked',
  'missing',
  'non_unique',
  'unverified',
] as const
const DIFF_LINE_KINDS = ['context', 'added', 'removed'] as const
const EXECUTION_STATUSES = ['passed', 'failed', 'error', 'timeout'] as const
const CASE_STATUSES = ['passed', 'failed', 'error', 'skipped'] as const
const LOCATOR_CHANGE_STATUSES = [
  'unchanged',
  'locator_changed_clear',
  'ambiguous',
  'removed',
] as const
const MAINTENANCE_STATUSES = [
  'clean',
  'clarification_required',
  'proposal_ready',
  'applied',
  'rejected',
] as const

/** Rejects a response that belongs to another session. */
export function expectSession<T extends { session_id: string }>(value: T, sessionId: string): T {
  if (value.session_id !== sessionId) {
    throw new ApiError('The API returned data for a different session.')
  }
  return value
}

// ─── Artifacts & validation ──────────────────────────────────────────────────

function readLocatorCheck(value: unknown): LocatorCheckResult {
  if (!isRecord(value)) invalid('locator check')
  return {
    property_name: readText(value.property_name, 'locator check property'),
    element_id: readOptionalText(value.element_id, 'locator check element ID'),
    locator_expression: readText(value.locator_expression, 'locator expression'),
    status: readEnum(value.status, LOCATOR_CHECK_STATUSES, 'locator check status'),
    match_count: readOptionalCount(value.match_count, 'locator match count'),
    detail: readOptionalText(value.detail, 'locator check detail'),
  }
}

export function readValidationReport(value: unknown): ValidationReport {
  if (!isRecord(value)) invalid('validation report')
  return {
    passed: readBoolean(value.passed, 'validation result'),
    syntax_ok: readBoolean(value.syntax_ok, 'syntax check'),
    security_ok: readBoolean(value.security_ok, 'security check'),
    pom_structure_ok: readBoolean(value.pom_structure_ok, 'POM structure check'),
    locators_verified: readBoolean(value.locators_verified, 'locator check'),
    // Backend default is `True`, so tolerate it being omitted.
    assertions_intact:
      value.assertions_intact === undefined
        ? true
        : readBoolean(value.assertions_intact, 'assertion integrity check'),
    errors: readStringList(value.errors, 'validation errors'),
    warnings: readStringList(value.warnings, 'validation warnings'),
    locator_checks: readList(value.locator_checks, 'locator checks', readLocatorCheck),
  }
}

export function readCodeArtifact(value: unknown): CodeArtifactPayload {
  if (!isRecord(value)) invalid('code artifact')
  return {
    page_object_filename: readId(value.page_object_filename, 'page object filename'),
    page_object_code: readText(value.page_object_code, 'page object code'),
    test_spec_filename: readId(value.test_spec_filename, 'test spec filename'),
    test_spec_code: readText(value.test_spec_code, 'test spec code'),
    element_bindings: readStringMap(value.element_bindings, 'element bindings'),
    change_summary: readOptionalText(value.change_summary, 'change summary'),
  }
}

export function readSuiteSummary(value: unknown): SuiteSummary {
  if (!isRecord(value)) invalid('test suite')
  return {
    suite_id: readId(value.suite_id, 'suite ID'),
    session_id: readId(value.session_id, 'suite session ID'),
    name: readText(value.name, 'suite name'),
    testing_goal: readOptionalText(value.testing_goal, 'suite testing goal'),
    url: readOptionalText(value.url, 'suite URL'),
    created_at: readId(value.created_at, 'suite creation time'),
    latest_plan_version: readOptionalCount(value.latest_plan_version, 'latest plan version'),
    latest_code_version: readOptionalCount(value.latest_code_version, 'latest code version'),
    version_count: readCount(value.version_count, 'suite version count'),
  }
}

export function readArtifactVersionSummary(value: unknown): ArtifactVersionSummary {
  if (!isRecord(value)) invalid('artifact version')
  const versionNumber = readCount(value.version_number, 'version number')
  if (versionNumber < 1) invalid('version number')

  return {
    version_id: readId(value.version_id, 'version ID'),
    session_id: readId(value.session_id, 'version session ID'),
    suite_id: readId(value.suite_id, 'version suite ID'),
    inspection_id: readId(value.inspection_id, 'version inspection ID'),
    snapshot_id: readOptionalText(value.snapshot_id, 'snapshot ID'),
    artifact_type: readEnum(value.artifact_type, ARTIFACT_TYPES, 'artifact type'),
    version_number: versionNumber,
    parent_version_id: readOptionalText(value.parent_version_id, 'parent version ID'),
    restored_from_version_id: readOptionalText(
      value.restored_from_version_id,
      'restored-from version ID',
    ),
    source_action: readEnum(value.source_action, SOURCE_ACTIONS, 'version source'),
    approval_status: readEnum(value.approval_status, APPROVAL_STATUSES, 'approval status'),
    approved_at: readOptionalText(value.approved_at, 'approval time'),
    created_at: readId(value.created_at, 'version creation time'),
  }
}

export function readArtifactVersionDetail(value: unknown): ArtifactVersionDetail {
  const summary = readArtifactVersionSummary(value)
  const record = value as Record<string, unknown>
  if (!isRecord(record.content)) invalid('artifact content')

  return {
    ...summary,
    validation: readOptional(record.validation, readValidationReport),
    content: record.content,
    canonical_text: readText(record.canonical_text, 'artifact text'),
  }
}

function readDiffLine(value: unknown): DiffLine {
  if (!isRecord(value)) invalid('diff line')
  return {
    kind: readEnum(value.kind, DIFF_LINE_KINDS, 'diff line kind'),
    old_line_no: readOptionalCount(value.old_line_no, 'diff line number'),
    new_line_no: readOptionalCount(value.new_line_no, 'diff line number'),
    text: readText(value.text, 'diff line text'),
  }
}

export function readArtifactDiff(value: unknown): ArtifactDiffResponse {
  if (!isRecord(value)) invalid('version diff')
  return {
    artifact_type: readEnum(value.artifact_type, ARTIFACT_TYPES, 'diff artifact type'),
    from_version: readCount(value.from_version, 'diff source version'),
    to_version: readCount(value.to_version, 'diff target version'),
    unified_diff: readText(value.unified_diff, 'unified diff'),
    lines: readList(value.lines, 'diff lines', readDiffLine),
  }
}

// ─── Execution runs ──────────────────────────────────────────────────────────

function readCaseResult(value: unknown): ExecutionCaseResult {
  if (!isRecord(value)) invalid('test case result')
  return {
    test_id: readId(value.test_id, 'test case ID'),
    title: readText(value.title, 'test case title'),
    status: readEnum(value.status, CASE_STATUSES, 'test case status'),
    duration_ms: readNonNegativeNumber(value.duration_ms, 'test case duration'),
    error_message: readOptionalText(value.error_message, 'test case error'),
    traceback: readOptionalText(value.traceback, 'test case traceback'),
    screenshot_base64: readOptionalText(value.screenshot_base64, 'failure screenshot'),
  }
}

export function readExecutionRunSummary(value: unknown): ExecutionRunSummary {
  if (!isRecord(value)) invalid('execution run')
  return {
    run_id: readId(value.run_id, 'run ID'),
    session_id: readId(value.session_id, 'run session ID'),
    code_version_id: readId(value.code_version_id, 'run code version ID'),
    target_url: readText(value.target_url, 'run target URL'),
    status: readEnum(value.status, EXECUTION_STATUSES, 'run status'),
    started_at: readId(value.started_at, 'run start time'),
    finished_at: readOptionalText(value.finished_at, 'run finish time'),
    execution_duration_ms: readNonNegativeNumber(value.execution_duration_ms, 'run duration'),
    passed_count: readCount(value.passed_count, 'passed count'),
    failed_count: readCount(value.failed_count, 'failed count'),
    total_count: readCount(value.total_count, 'total count'),
  }
}

export function readExecutionRunDetail(value: unknown): ExecutionRunDetail {
  const summary = readExecutionRunSummary(value)
  const record = value as Record<string, unknown>
  return {
    ...summary,
    stdout: readText(record.stdout ?? '', 'run output'),
    stderr: readText(record.stderr ?? '', 'run error output'),
    blocked_origins: readStringList(record.blocked_origins, 'blocked origins'),
    cases: readList(record.cases, 'test case results', readCaseResult),
  }
}

// ─── Maintenance reports ─────────────────────────────────────────────────────

function readCandidate(value: unknown): CandidateEvidence {
  if (!isRecord(value)) invalid('locator candidate')
  const strategy = readOptional(value.locator_strategy, (item) =>
    isRecord(item) ? item : invalid('candidate locator strategy'),
  )
  return {
    rescan_element_id: readId(value.rescan_element_id, 'candidate element ID'),
    label: readText(value.label, 'candidate label'),
    role: readOptionalText(value.role, 'candidate role'),
    locator_strategy: strategy,
    python_locator: readOptionalText(value.python_locator, 'candidate locator'),
    match_count: readCount(value.match_count, 'candidate match count'),
    total_score: isFiniteNumber(value.total_score) ? value.total_score : invalid('candidate score'),
    signal_scores: readNumberMap(value.signal_scores, 'candidate signal scores'),
    evidence_notes: readStringList(value.evidence_notes, 'candidate evidence'),
  }
}

function readLocatorDiffItem(value: unknown): LocatorDiffItem {
  if (!isRecord(value)) invalid('locator change')
  return {
    baseline_element_id: readId(value.baseline_element_id, 'baseline element ID'),
    pom_property_name: readText(value.pom_property_name, 'POM property name'),
    old_label: readText(value.old_label, 'old element label'),
    old_locator: readText(value.old_locator, 'old locator'),
    affected_test_ids: readStringList(value.affected_test_ids, 'affected test IDs'),
    status: readEnum(value.status, LOCATOR_CHANGE_STATUSES, 'locator change status'),
    recommended_candidate: readOptional(value.recommended_candidate, readCandidate),
    candidates: readList(value.candidates, 'locator candidates', readCandidate),
    score_margin: readOptionalNumber(value.score_margin, 'score margin'),
    explanation: readOptionalText(value.explanation, 'change explanation'),
  }
}

export function readMaintenanceReport(value: unknown): MaintenanceReportResponse {
  if (!isRecord(value)) invalid('maintenance report')
  return {
    report_id: readId(value.report_id, 'report ID'),
    session_id: readId(value.session_id, 'report session ID'),
    baseline_snapshot_id: readId(value.baseline_snapshot_id, 'baseline snapshot ID'),
    rescan_inspection_id: readId(value.rescan_inspection_id, 'rescan inspection ID'),
    code_version_id: readId(value.code_version_id, 'report code version ID'),
    status: readEnum(value.status, MAINTENANCE_STATUSES, 'maintenance status'),
    created_at: readId(value.created_at, 'report creation time'),
    diff_items: readList(value.diff_items, 'locator changes', readLocatorDiffItem),
    clarification_question: readOptionalText(
      value.clarification_question,
      'clarification question',
    ),
    proposed_code: readOptional(value.proposed_code, readCodeArtifact),
    proposed_validation: readOptional(value.proposed_validation, readValidationReport),
    proposed_unified_diff: readOptionalText(value.proposed_unified_diff, 'proposed diff'),
    applied_code_version_id: readOptionalText(
      value.applied_code_version_id,
      'applied code version ID',
    ),
  }
}

// ─── Usage telemetry ─────────────────────────────────────────────────────────

function readModelCall(value: unknown): ModelCallRecord {
  if (!isRecord(value)) invalid('model call')
  return {
    call_id: readCount(value.call_id, 'model call ID'),
    session_id: readId(value.session_id, 'model call session ID'),
    inspection_id: readOptionalText(value.inspection_id, 'model call inspection ID'),
    model: readId(value.model, 'model name'),
    provider: readOptionalText(value.provider, 'model provider'),
    setup: readOptionalText(value.setup, 'model setup'),
    purpose: readOptionalText(value.purpose, 'model call purpose'),
    agent_role: readOptionalText(value.agent_role, 'agent role'),
    artifact_version_id: readOptionalText(value.artifact_version_id, 'artifact version ID'),
    element_ids: readStringList(value.element_ids, 'model call element IDs'),
    prompt_tokens: readOptionalCount(value.prompt_tokens, 'prompt tokens'),
    completion_tokens: readOptionalCount(value.completion_tokens, 'completion tokens'),
    total_tokens: readOptionalCount(value.total_tokens, 'total tokens'),
    tokens_estimated: readOptionalBoolean(value.tokens_estimated, 'token estimate flag') ?? false,
    reused: readOptionalBoolean(value.reused, 'reused flag') ?? false,
    response_time_ms: readNonNegativeNumber(value.response_time_ms, 'model response time'),
    created_at: readId(value.created_at, 'model call time'),
  }
}

function readUsageSummary(value: unknown): ModelUsageSummary {
  if (!isRecord(value)) invalid('usage summary')
  return {
    call_count: readCount(value.call_count, 'model call count'),
    fresh_call_count: readCount(value.fresh_call_count, 'fresh call count'),
    reused_call_count: readCount(value.reused_call_count, 'reused call count'),
    total_tokens: readOptionalCount(value.total_tokens, 'total tokens'),
    tokens_estimated: readOptionalBoolean(value.tokens_estimated, 'token estimate flag') ?? false,
    average_response_time_ms: readOptionalNumber(
      value.average_response_time_ms,
      'average response time',
    ),
    average_total_tokens: readOptionalNumber(value.average_total_tokens, 'average tokens'),
  }
}

function readExecutionTelemetry(value: unknown): ExecutionTelemetrySummary {
  if (!isRecord(value)) invalid('execution telemetry')
  return {
    run_count: readCount(value.run_count ?? 0, 'run count'),
    passed_run_count: readCount(value.passed_run_count ?? 0, 'passed run count'),
    failed_run_count: readCount(value.failed_run_count ?? 0, 'failed run count'),
    error_run_count: readCount(value.error_run_count ?? 0, 'error run count'),
    timeout_run_count: readCount(value.timeout_run_count ?? 0, 'timeout run count'),
    total_case_count: readCount(value.total_case_count ?? 0, 'total case count'),
    total_execution_duration_ms: readNonNegativeNumber(
      value.total_execution_duration_ms ?? 0,
      'total execution time',
    ),
    average_execution_duration_ms: readOptionalNumber(
      value.average_execution_duration_ms,
      'average execution time',
    ),
    max_execution_duration_ms: readOptionalNumber(
      value.max_execution_duration_ms,
      'longest execution time',
    ),
  }
}

export function readUsageResponse(value: unknown): UsageResponse {
  if (!isRecord(value)) invalid('usage report')
  const byRole: Record<string, ModelUsageSummary> = {}
  if (value.summary_by_agent_role !== undefined && value.summary_by_agent_role !== null) {
    if (!isRecord(value.summary_by_agent_role)) invalid('usage by agent role')
    for (const [role, summary] of Object.entries(value.summary_by_agent_role)) {
      byRole[role] = readUsageSummary(summary)
    }
  }
  return {
    summary: readUsageSummary(value.summary),
    calls: readList(value.calls, 'model calls', readModelCall),
    summary_by_agent_role: byRole,
    execution: readOptional(value.execution, readExecutionTelemetry),
  }
}
