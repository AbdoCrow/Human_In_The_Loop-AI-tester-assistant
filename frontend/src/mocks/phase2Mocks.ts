/**
 * ╔══════════════════════════════════════════════════════════════════════════╗
 * ║  MOCK(Phase 2): TEMPORARY. NOT THE FINAL IMPLEMENTATION.                 ║
 * ║                                                                          ║
 * ║  In-memory stand-in for the Phase 2 backend routes (code review,         ║
 * ║  isolated runs, assisted maintenance, versioning) while the real ones    ║
 * ║  sit on the unmerged `storage-phase2` branch.                            ║
 * ║                                                                          ║
 * ║  Used only when `USE_PHASE2_MOCKS` is true (see `api/phase2Client.ts`). ║
 * ║  Delete the whole `src/mocks/` folder once it is merged.                 ║
 * ╚══════════════════════════════════════════════════════════════════════════╝
 *
 * It mimics the backend's rules so the UI can be built against realistic
 * behaviour:
 * - versions are immutable; every change adds a new `pending_review` version
 * - only an approved, validated code version can be executed (HTTP 409 otherwise)
 * - restore is non-destructive (copies an old version into a new head)
 * - maintenance: rescan → (clarify ambiguous) → proposal → approve/reject
 *
 * The data is hand-written to match `demo_site/` (no browser is launched):
 * - code and test runs follow the v1 login page (`demo_site/v1/index.html`);
 *   the first AI draft fails TC-002 on purpose, and any revision fixes it
 * - a rescan with no URL or a `/v1/` URL is clean; any other URL gets the
 *   v2 changes (email data-testid renamed, Sign In split into two buttons)
 *
 * State lives in memory and is lost on page reload.
 */

import type {
  ArtifactDiffResponse,
  ArtifactType,
  ArtifactVersionDetail,
  ArtifactVersionSummary,
  CandidateEvidence,
  CodeArtifactPayload,
  CodeEditPayload,
  DiffLine,
  ExecutionCaseResult,
  ExecutionRunDetail,
  ExecutionRunSummary,
  LocatorDiffItem,
  MaintenanceReportResponse,
  SourceAction,
  ValidationReport,
} from '../phase2Types'
import { ApiError } from '../api/errors'

// ─── Mock state ──────────────────────────────────────────────────────────────

interface MockSessionState {
  versions: Record<ArtifactType, ArtifactVersionDetail[]>
  runs: ExecutionRunDetail[]
  reports: Map<string, MaintenanceReportResponse>
}

const sessions = new Map<string, MockSessionState>()
let idCounter = 0

// Matches `demo_site/` served with:
//   python -m http.server 8080 --bind 127.0.0.1 --directory demo_site
const DEMO_V1_URL = 'http://127.0.0.1:8080/v1/'
const MOCK_INSPECTION_ID = 'mock-inspection-1'
const MOCK_SNAPSHOT_ID = 'mock-snapshot-1'

function nextId(prefix: string): string {
  idCounter += 1
  return `mock-${prefix}-${Date.now().toString(36)}-${idCounter}`
}

function now(): string {
  return new Date().toISOString()
}

/** Simulated network latency so loading states are visible in the UI. */
function delay(ms = 400 + Math.random() * 500): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function clone<T>(value: T): T {
  return structuredClone(value)
}

function getState(sessionId: string): MockSessionState {
  let state = sessions.get(sessionId)
  if (!state) {
    state = { versions: { test_plan: [], playwright_code: [] }, runs: [], reports: new Map() }
    sessions.set(sessionId, state)
    seedTestPlan(sessionId, state)
  }
  return state
}

function notFound(what: string): never {
  throw new ApiError(`${what} was not found.`, 404)
}

function conflict(message: string): never {
  throw new ApiError(message, 409)
}

// ─── Mock artifacts (hand-written to match `demo_site/v1/index.html`) ──────

/** What the v1 page does: see the inline script in `demo_site/v1/index.html`. */
const DEMO_ERROR_TEXT = 'Invalid email or password.'
/**
 * An obviously wrong expectation in the first AI draft (a rejected 3-character
 * password cannot show a success message), so the run fails on purpose.
 */
const DRAFT_WRONG_ERROR_TEXT = 'Login successful!'

const MOCK_TEST_PLAN = {
  test_cases: [
    {
      test_id: 'TC-001',
      title: 'Valid email and password show a welcome message',
      steps: ['Fill Email with tester@example.com', 'Fill Password with secret123', 'Click Sign In'],
      expected: 'Status message reads "Welcome, tester@example.com"',
    },
    {
      test_id: 'TC-002',
      title: 'A password shorter than 6 characters is rejected',
      steps: ['Fill Email with tester@example.com', 'Fill Password with 123', 'Click Sign In'],
      expected: `Status message reads "${DEMO_ERROR_TEXT}"`,
    },
    {
      test_id: 'TC-003',
      title: 'An empty email is rejected',
      steps: ['Leave Email empty', 'Fill Password with secret123', 'Click Sign In'],
      expected: `Status message reads "${DEMO_ERROR_TEXT}"`,
    },
  ],
}

/** POM property -> observed element (IDs follow the order of the v1 page). */
const DEMO_ELEMENTS = {
  email_input: { element_id: 'E1', locator: 'self.page.get_by_test_id("login-email")' },
  password_input: { element_id: 'E2', locator: 'self.page.get_by_test_id("login-password")' },
  submit_button: { element_id: 'E3', locator: 'self.page.get_by_test_id("login-submit")' },
  status_message: { element_id: 'E4', locator: 'self.page.get_by_role("status")' },
}

const MOCK_LOCATORS: Record<string, string> = Object.fromEntries(
  Object.entries(DEMO_ELEMENTS).map(([name, element]) => [name, element.locator]),
)

const ELEMENT_BINDINGS: Record<string, string> = Object.fromEntries(
  Object.entries(DEMO_ELEMENTS).map(([name, element]) => [name, element.element_id]),
)

function pageObjectCode(locators: Record<string, string>): string {
  return [
    'from playwright.sync_api import Page',
    '',
    '',
    'class DemoLoginPage:',
    '    def __init__(self, page: Page) -> None:',
    '        self.page = page',
    ...Object.entries(locators).map(([name, locator]) => `        self.${name} = ${locator}`),
    '',
    '    def login(self, email: str, password: str) -> None:',
    '        self.email_input.fill(email)',
    '        self.password_input.fill(password)',
    '        self.submit_button.click()',
    '',
  ].join('\n')
}

function testSpecCode(shortPasswordError: string, note?: string): string {
  return [
    'from playwright.sync_api import Page, expect',
    '',
    'from pages.demo_login_page import DemoLoginPage',
    '',
    ...(note ? [`# ${note}`, ''] : []),
    '',
    'def test_tc_001_valid_login(page: Page) -> None:',
    '    login = DemoLoginPage(page)',
    '    login.login("tester@example.com", "secret123")',
    '    expect(login.status_message).to_have_text("Welcome, tester@example.com")',
    '',
    '',
    'def test_tc_002_short_password(page: Page) -> None:',
    '    login = DemoLoginPage(page)',
    '    login.login("tester@example.com", "123")',
    `    expect(login.status_message).to_have_text("${shortPasswordError}")`,
    '',
    '',
    'def test_tc_003_empty_email(page: Page) -> None:',
    '    login = DemoLoginPage(page)',
    '    login.login("", "secret123")',
    `    expect(login.status_message).to_have_text("${DEMO_ERROR_TEXT}")`,
    '',
  ].join('\n')
}

function codePayload(
  locators: Record<string, string>,
  testSpec: string,
  changeSummary: string | null,
): CodeArtifactPayload {
  return {
    page_object_filename: 'pages/demo_login_page.py',
    page_object_code: pageObjectCode(locators),
    test_spec_filename: 'tests/test_demo_login.py',
    test_spec_code: testSpec,
    element_bindings: { ...ELEMENT_BINDINGS },
    change_summary: changeSummary,
  }
}

function passingValidation(locators: Record<string, string>): ValidationReport {
  return {
    passed: true,
    syntax_ok: true,
    security_ok: true,
    pom_structure_ok: true,
    locators_verified: true,
    assertions_intact: true,
    errors: [],
    warnings: [],
    locator_checks: Object.entries(locators).map(([name, locator]) => ({
      property_name: name,
      element_id: ELEMENT_BINDINGS[name] ?? null,
      locator_expression: locator,
      status: 'verified_unique',
      match_count: 1,
      detail: null,
    })),
  }
}

function canonicalCodeText(code: CodeArtifactPayload): string {
  return [
    `# === ${code.page_object_filename} ===`,
    code.page_object_code,
    `# === ${code.test_spec_filename} ===`,
    code.test_spec_code,
  ].join('\n')
}

function canonicalPlanText(plan: typeof MOCK_TEST_PLAN): string {
  return plan.test_cases
    .map((test) => [
      `${test.test_id}: ${test.title}`,
      ...test.steps.map((step, index) => `  ${index + 1}. ${step}`),
      `  Expected: ${test.expected}`,
    ].join('\n'))
    .join('\n\n')
}

function addVersion(
  sessionId: string,
  state: MockSessionState,
  artifactType: ArtifactType,
  fields: {
    source_action: SourceAction
    content: Record<string, unknown>
    canonical_text: string
    validation: ValidationReport | null
    parent_version_id?: string | null
    restored_from_version_id?: string | null
    approved?: boolean
  },
): ArtifactVersionDetail {
  const list = state.versions[artifactType]
  const createdAt = now()
  const version: ArtifactVersionDetail = {
    version_id: nextId(artifactType === 'test_plan' ? 'plan' : 'code'),
    session_id: sessionId,
    inspection_id: MOCK_INSPECTION_ID,
    snapshot_id: MOCK_SNAPSHOT_ID,
    artifact_type: artifactType,
    version_number: list.length + 1,
    parent_version_id: fields.parent_version_id ?? list[list.length - 1]?.version_id ?? null,
    restored_from_version_id: fields.restored_from_version_id ?? null,
    source_action: fields.source_action,
    approval_status: fields.approved ? 'approved' : 'pending_review',
    approved_at: fields.approved ? createdAt : null,
    created_at: createdAt,
    validation: fields.validation,
    content: fields.content,
    canonical_text: fields.canonical_text,
  }
  list.push(version)
  return version
}

function seedTestPlan(sessionId: string, state: MockSessionState): void {
  addVersion(sessionId, state, 'test_plan', {
    source_action: 'ai_generated',
    content: clone(MOCK_TEST_PLAN),
    canonical_text: canonicalPlanText(MOCK_TEST_PLAN),
    validation: null,
    approved: true,
  })
}

function addCodeVersion(
  sessionId: string,
  state: MockSessionState,
  sourceAction: SourceAction,
  code: CodeArtifactPayload,
  validation: ValidationReport,
  parentVersionId?: string,
): ArtifactVersionDetail {
  return addVersion(sessionId, state, 'playwright_code', {
    source_action: sourceAction,
    content: { ...code },
    canonical_text: canonicalCodeText(code),
    validation,
    parent_version_id: parentVersionId,
  })
}

function findCodeVersionById(state: MockSessionState, versionId: string): ArtifactVersionDetail {
  return state.versions.playwright_code.find((version) => version.version_id === versionId) ??
    notFound('Code version')
}

function findVersionByNumber(
  state: MockSessionState,
  artifactType: ArtifactType,
  versionNumber: number,
): ArtifactVersionDetail {
  return state.versions[artifactType].find((version) => version.version_number === versionNumber) ??
    notFound(`Version ${versionNumber}`)
}

function toSummary(version: ArtifactVersionDetail): ArtifactVersionSummary {
  const { validation: _validation, content: _content, canonical_text: _text, ...summary } = version
  return summary
}

// ─── Simple line diff (the real backend uses Python difflib) ─────────────────

function diffLines(before: string, after: string): DiffLine[] {
  const a = before.split('\n')
  const b = after.split('\n')
  const lcs: number[][] = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0))

  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      lcs[i][j] = a[i] === b[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1])
    }
  }

  const lines: DiffLine[] = []
  let i = 0
  let j = 0
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      lines.push({ kind: 'context', old_line_no: i + 1, new_line_no: j + 1, text: a[i] })
      i += 1
      j += 1
    } else if (j < b.length && (i >= a.length || lcs[i][j + 1] > lcs[i + 1][j])) {
      lines.push({ kind: 'added', old_line_no: null, new_line_no: j + 1, text: b[j] })
      j += 1
    } else {
      lines.push({ kind: 'removed', old_line_no: i + 1, new_line_no: null, text: a[i] })
      i += 1
    }
  }
  return lines
}

function unifiedDiff(lines: DiffLine[], fromLabel: string, toLabel: string): string {
  if (lines.every((line) => line.kind === 'context')) return ''
  const oldCount = lines.filter((line) => line.kind !== 'added').length
  const newCount = lines.filter((line) => line.kind !== 'removed').length
  const prefix = { context: ' ', added: '+', removed: '-' } as const
  return [
    `--- ${fromLabel}`,
    `+++ ${toLabel}`,
    `@@ -1,${oldCount} +1,${newCount} @@`,
    ...lines.map((line) => `${prefix[line.kind]}${line.text}`),
  ].join('\n')
}

/**
 * Draws a stand-in "failure screenshot" of the v1 page so the screenshot
 * viewer has something to show. Returns raw base64 PNG, like the backend.
 */
function mockFailureScreenshot(testId: string): string | null {
  if (typeof document === 'undefined') return null
  const canvas = document.createElement('canvas')
  canvas.width = 640
  canvas.height = 360
  const context = canvas.getContext('2d')
  if (!context) return null
  context.fillStyle = '#ffffff'
  context.fillRect(0, 0, 640, 360)
  context.fillStyle = '#202435'
  context.font = 'bold 26px sans-serif'
  context.fillText('Demo Portal (v1)', 32, 56)
  context.font = '16px sans-serif'
  context.fillText('Email', 32, 100)
  context.strokeStyle = '#999999'
  context.strokeRect(32, 110, 300, 32)
  context.fillText('tester@example.com', 42, 132)
  context.fillText('Password', 32, 170)
  context.strokeRect(32, 180, 300, 32)
  context.fillText('•••', 42, 202)
  context.fillStyle = '#e9e9ed'
  context.fillRect(32, 228, 90, 32)
  context.fillStyle = '#202435'
  context.fillText('Sign In', 48, 250)
  context.fillStyle = '#a23243'
  context.fillText(DEMO_ERROR_TEXT, 32, 296)
  context.font = '12px sans-serif'
  context.fillStyle = '#6e7285'
  context.fillText(`MOCK screenshot: ${testId} failed`, 32, 340)
  return canvas.toDataURL('image/png').replace(/^data:image\/png;base64,/, '')
}

/** Rough stand-in for Member 1's validator, enough to exercise the approval gate. */
function validateEdit(code: CodeArtifactPayload, baseSpec: string): ValidationReport {
  const report = passingValidation(MOCK_LOCATORS)
  const source = `${code.page_object_code}\n${code.test_spec_code}`
  const forbidden = ['import os', 'import subprocess', 'eval(', 'exec(', '__import__']
    .filter((needle) => source.includes(needle))
  if (forbidden.length) {
    report.security_ok = false
    report.errors.push(...forbidden.map((needle) => `Security: "${needle}" is not allowed.`))
  }
  if (!/class \w+/.test(code.page_object_code)) {
    report.pom_structure_ok = false
    report.errors.push('POM structure: the page object file must define a class.')
  }
  const countExpects = (text: string) => (text.match(/expect\(/g) ?? []).length
  if (countExpects(code.test_spec_code) < countExpects(baseSpec)) {
    report.assertions_intact = false
    report.warnings.push('Assertion Integrity: this edit removes one or more expect() assertions.')
  }
  report.passed = report.errors.length === 0
  return report
}

// ─── Mock endpoints (same signatures as phase2Client minus `signal`) ─────────

export async function generateCode(
  sessionId: string,
  planVersionId: string,
): Promise<ArtifactVersionDetail> {
  await delay(1200)
  const state = getState(sessionId)
  if (!planVersionId.trim()) conflict('An approved test plan version is required.')
  // Mock behaviour: the first AI draft guesses the wrong error text in TC-002,
  // so its run fails and the "revise after a failed run" flow can be tried.
  const code = codePayload(
    MOCK_LOCATORS,
    testSpecCode(DRAFT_WRONG_ERROR_TEXT),
    'Generated from the approved test plan (mock).',
  )
  const version = addCodeVersion(sessionId, state, 'ai_generated', code, passingValidation(MOCK_LOCATORS))
  version.content.plan_version_id = planVersionId
  return clone(version)
}

export async function reviseCode(
  sessionId: string,
  codeVersionId: string,
  feedback: string,
  executionRunId?: string,
): Promise<ArtifactVersionDetail> {
  await delay(1200)
  const state = getState(sessionId)
  const base = findCodeVersionById(state, codeVersionId)
  if (!feedback.trim()) conflict('Feedback is required to revise code.')
  if (executionRunId && !state.runs.some((run) => run.run_id === executionRunId)) {
    notFound('Execution run')
  }

  // Mock behaviour: any revision fixes the error text to what v1 really shows.
  const baseCode = base.content as unknown as CodeArtifactPayload
  const code: CodeArtifactPayload = {
    ...baseCode,
    element_bindings: { ...baseCode.element_bindings },
    test_spec_code: testSpecCode(
      DEMO_ERROR_TEXT,
      `Revision note: ${feedback.trim().replace(/\s+/g, ' ').slice(0, 80)}`,
    ),
    change_summary: `Revised per tester feedback: ${feedback.trim().slice(0, 120)}`,
  }
  return clone(addCodeVersion(
    sessionId,
    state,
    'feedback_revision',
    code,
    passingValidation(MOCK_LOCATORS),
    base.version_id,
  ))
}

export async function approveCodeVersion(
  sessionId: string,
  versionNumber: number,
  decision: 'approve' | 'reject',
): Promise<ArtifactVersionDetail> {
  await delay()
  const version = findVersionByNumber(getState(sessionId), 'playwright_code', versionNumber)
  if (decision === 'approve' && version.validation && !version.validation.passed) {
    conflict('This version failed validation and cannot be approved for execution.')
  }
  version.approval_status = decision === 'approve' ? 'approved' : 'rejected'
  version.approved_at = decision === 'approve' ? now() : null
  return clone(version)
}

export async function editCodeVersion(
  sessionId: string,
  versionNumber: number,
  edit: CodeEditPayload,
): Promise<ArtifactVersionDetail> {
  await delay()
  const state = getState(sessionId)
  const base = findVersionByNumber(state, 'playwright_code', versionNumber)
  const baseCode = base.content as unknown as CodeArtifactPayload
  const edited: CodeArtifactPayload = {
    ...baseCode,
    page_object_code: edit.page_object_code,
    test_spec_code: edit.test_spec_code,
    element_bindings: { ...(edit.element_bindings ?? baseCode.element_bindings) },
    change_summary: 'Manual edit by tester.',
  }
  if (canonicalCodeText(edited) === base.canonical_text) {
    conflict('The edit makes no changes to this version.')
  }
  return clone(addCodeVersion(
    sessionId,
    state,
    'human_edit',
    edited,
    validateEdit(edited, baseCode.test_spec_code),
    base.version_id,
  ))
}

export async function runApprovedTests(
  sessionId: string,
  codeVersionId: string,
  testIds?: string[],
): Promise<ExecutionRunDetail> {
  await delay(1800)
  const state = getState(sessionId)
  const version = findCodeVersionById(state, codeVersionId)
  if (version.approval_status !== 'approved') {
    conflict('Only an approved code version can be executed.')
  }

  const allCases = MOCK_TEST_PLAN.test_cases.filter(
    (test) => !testIds?.length || testIds.includes(test.test_id),
  )
  // Mock behaviour: no browser runs. TC-002 "fails" while the spec still
  // expects the draft's wrong text; every other case passes.
  const spec = String(version.content.test_spec_code ?? '')
  const failingId = spec.includes(DRAFT_WRONG_ERROR_TEXT) ? 'TC-002' : null
  const startedAt = new Date()

  const cases: ExecutionCaseResult[] = allCases.map((test, index) => {
    const failed = test.test_id === failingId
    return {
      test_id: test.test_id,
      title: test.title,
      status: failed ? 'failed' : 'passed',
      duration_ms: 600 + index * 250,
      error_message: failed
        ? `AssertionError: Locator expected to have text "${DRAFT_WRONG_ERROR_TEXT}"\nActual value: "${DEMO_ERROR_TEXT}"`
        : null,
      traceback: failed
        ? `  File "tests/test_demo_login.py", line 17, in test_tc_002_short_password\n    expect(login.status_message).to_have_text("${DRAFT_WRONG_ERROR_TEXT}")`
        : null,
      screenshot_base64: failed ? mockFailureScreenshot(test.test_id) : null,
    }
  })

  const passed = cases.filter((test) => test.status === 'passed').length
  const duration = cases.reduce((total, test) => total + test.duration_ms, 0) + 900
  const run: ExecutionRunDetail = {
    run_id: nextId('run'),
    session_id: sessionId,
    code_version_id: codeVersionId,
    target_url: DEMO_V1_URL,
    status: passed === cases.length ? 'passed' : 'failed',
    started_at: startedAt.toISOString(),
    finished_at: new Date(startedAt.getTime() + duration).toISOString(),
    execution_duration_ms: duration,
    passed_count: passed,
    failed_count: cases.length - passed,
    total_count: cases.length,
    stdout: `[mock] pytest tests/test_demo_login.py\n${passed} passed, ${cases.length - passed} failed`,
    stderr: '',
    blocked_origins: [],
    cases,
  }
  state.runs.push(run)
  return clone(run)
}

export async function listExecutionRuns(sessionId: string): Promise<ExecutionRunSummary[]> {
  await delay()
  return getState(sessionId).runs
    .map(({ stdout: _o, stderr: _e, blocked_origins: _b, cases: _c, ...summary }) => clone(summary))
    .reverse()
}

export async function getExecutionRun(sessionId: string, runId: string): Promise<ExecutionRunDetail> {
  await delay(250)
  const run = getState(sessionId).runs.find((item) => item.run_id === runId)
  return clone(run ?? notFound('Execution run'))
}

function candidate(
  id: string,
  label: string,
  role: string,
  testId: string,
  score: number,
  signals: Record<string, number>,
  notes: string[],
): CandidateEvidence {
  return {
    rescan_element_id: id,
    label,
    role,
    locator_strategy: { strategy: 'test_id', test_id: testId },
    python_locator: `self.page.get_by_test_id("${testId}")`,
    match_count: 1,
    total_score: score,
    signal_scores: signals,
    evidence_notes: notes,
  }
}

function unchangedItem(
  name: keyof typeof DEMO_ELEMENTS,
  label: string,
  affected: string[],
): LocatorDiffItem {
  return {
    baseline_element_id: DEMO_ELEMENTS[name].element_id,
    pom_property_name: name,
    old_label: label,
    old_locator: DEMO_ELEMENTS[name].locator,
    affected_test_ids: affected,
    status: 'unchanged',
    recommended_candidate: null,
    candidates: [],
    score_margin: null,
    explanation: null,
  }
}

const ALL_TESTS = ['TC-001', 'TC-002', 'TC-003']

/**
 * Mock behaviour: rescanning the baseline (no URL, or a `/v1/` URL) reports no
 * changes. Any other URL is treated as `demo_site/v2/`, with its two planned
 * scenarios: a clear email `data-testid` rename and an ambiguous Sign In split.
 */
export async function rescanForMaintenance(
  sessionId: string,
  codeVersionId: string,
  url?: string,
): Promise<MaintenanceReportResponse> {
  await delay(1500)
  const state = getState(sessionId)
  findCodeVersionById(state, codeVersionId)
  const isBaseline = !url?.trim() || url.includes('/v1')

  const base = {
    report_id: nextId('report'),
    session_id: sessionId,
    baseline_snapshot_id: MOCK_SNAPSHOT_ID,
    rescan_inspection_id: nextId('rescan'),
    code_version_id: codeVersionId,
    created_at: now(),
    proposed_code: null,
    proposed_validation: null,
    proposed_unified_diff: null,
    applied_code_version_id: null,
  }

  if (isBaseline) {
    const report: MaintenanceReportResponse = {
      ...base,
      status: 'clean',
      clarification_question: null,
      diff_items: [
        unchangedItem('email_input', 'Email', ALL_TESTS),
        unchangedItem('password_input', 'Password', ALL_TESTS),
        unchangedItem('submit_button', 'Sign In', ALL_TESTS),
        unchangedItem('status_message', 'Status', ALL_TESTS),
      ],
    }
    state.reports.set(report.report_id, report)
    return clone(report)
  }

  const emailCandidate = candidate(
    'R1', 'Email', 'textbox', 'account-email-field', 0.91,
    { label: 1, input_type: 1, form: 1, position: 0.95, test_id: 0 },
    [
      'Same label "Email", same form and same input type.',
      'data-testid changed from "login-email" to "account-email-field".',
    ],
  )
  const memberButton = candidate(
    'R3', 'Sign In (Member)', 'button', 'member-signin', 0.72,
    { role: 1, text: 0.7, submits_form: 1, position: 0.8 },
    ['type="submit", like the old Sign In button.', 'Text contains the old text "Sign In".'],
  )
  const guestButton = candidate(
    'R4', 'Sign In (Guest)', 'button', 'guest-signin', 0.68,
    { role: 1, text: 0.7, submits_form: 0, position: 0.75 },
    ['Text contains the old text "Sign In".', 'type="button", so it does not submit the form.'],
  )

  const report: MaintenanceReportResponse = {
    ...base,
    status: 'clarification_required',
    clarification_question:
      'The "Sign In" button was replaced by two buttons. Which should submit_button use: ' +
      '"Sign In (Member)" or "Sign In (Guest)"?',
    diff_items: [
      {
        ...unchangedItem('email_input', 'Email', ALL_TESTS),
        status: 'locator_changed_clear',
        recommended_candidate: emailCandidate,
        candidates: [emailCandidate],
        score_margin: 0.91,
        explanation: 'The email field\'s data-testid changed; its label, form and type did not.',
      },
      unchangedItem('password_input', 'Password', ALL_TESTS),
      {
        ...unchangedItem('submit_button', 'Sign In', ALL_TESTS),
        status: 'ambiguous',
        candidates: [memberButton, guestButton],
        score_margin: 0.04,
        explanation: 'Two new buttons match the old "Sign In" button almost equally well.',
      },
      unchangedItem('status_message', 'Status', ALL_TESTS),
    ],
  }
  state.reports.set(report.report_id, report)
  return clone(report)
}

function requireReport(sessionId: string, reportId: string): MaintenanceReportResponse {
  return getState(sessionId).reports.get(reportId) ?? notFound('Maintenance report')
}

export async function clarifyMaintenanceReport(
  sessionId: string,
  reportId: string,
  selections: Array<{
    baseline_element_id: string
    selected_rescan_element_id?: string | null
    guidance?: string | null
  }>,
): Promise<MaintenanceReportResponse> {
  await delay(1000)
  const state = getState(sessionId)
  const report = requireReport(sessionId, reportId)
  if (report.status !== 'clarification_required') {
    conflict('This report does not need clarification.')
  }
  if (!selections.length) conflict('Select a candidate or give guidance for each ambiguous element.')

  for (const selection of selections) {
    const item = report.diff_items.find(
      (entry) => entry.baseline_element_id === selection.baseline_element_id,
    ) ?? notFound(`Element ${selection.baseline_element_id}`)
    const chosen = item.candidates.find(
      (entry) => entry.rescan_element_id === selection.selected_rescan_element_id,
    )
    if (selection.selected_rescan_element_id && !chosen) notFound('Selected candidate')
    if (!chosen && !selection.guidance?.trim()) {
      conflict(`Choose a candidate or give guidance for ${item.pom_property_name}.`)
    }
    item.recommended_candidate = chosen ?? item.candidates[0] ?? null
    item.status = 'locator_changed_clear'
    item.explanation = chosen
      ? `Tester picked "${chosen.label}".`
      : `Tester guidance: ${selection.guidance?.trim()}`
  }

  const unresolved = report.diff_items.some((item) => item.status === 'ambiguous')
  if (unresolved) {
    report.clarification_question = 'Some elements are still ambiguous. Pick a candidate for each.'
    return clone(report)
  }

  const repairedLocators: Record<string, string> = { ...MOCK_LOCATORS }
  for (const item of report.diff_items) {
    const locator = item.recommended_candidate?.python_locator
    if (item.status === 'locator_changed_clear' && locator) {
      repairedLocators[item.pom_property_name] = locator
    }
  }

  const base = findCodeVersionById(state, report.code_version_id)
  const baseCode = base.content as unknown as CodeArtifactPayload
  const proposed: CodeArtifactPayload = {
    ...baseCode,
    element_bindings: { ...baseCode.element_bindings },
    page_object_code: pageObjectCode(repairedLocators),
    change_summary: 'Repaired changed locators after rescan (mock).',
  }
  const lines = diffLines(base.canonical_text, canonicalCodeText(proposed))

  report.status = 'proposal_ready'
  report.clarification_question = null
  report.proposed_code = proposed
  report.proposed_validation = passingValidation(repairedLocators)
  report.proposed_unified_diff = unifiedDiff(lines, `v${base.version_number}`, 'proposed')
  return clone(report)
}

export async function decideMaintenanceRepair(
  sessionId: string,
  reportId: string,
  decision: 'approve_repair' | 'reject_repair',
): Promise<MaintenanceReportResponse> {
  await delay()
  const state = getState(sessionId)
  const report = requireReport(sessionId, reportId)
  if (report.status !== 'proposal_ready' || !report.proposed_code) {
    conflict('There is no repair proposal to decide on.')
  }

  if (decision === 'reject_repair') {
    report.status = 'rejected'
    return clone(report)
  }

  const repaired = addCodeVersion(
    sessionId,
    state,
    'maintenance_repair',
    clone(report.proposed_code),
    report.proposed_validation ?? passingValidation(MOCK_LOCATORS),
    report.code_version_id,
  )
  report.status = 'applied'
  report.applied_code_version_id = repaired.version_id
  return clone(report)
}

export async function listArtifactVersions(
  sessionId: string,
  artifactType: ArtifactType,
): Promise<ArtifactVersionSummary[]> {
  await delay()
  return getState(sessionId).versions[artifactType].map((version) => clone(toSummary(version)))
}

export async function getArtifactVersion(
  sessionId: string,
  artifactType: ArtifactType,
  versionNumber: number,
): Promise<ArtifactVersionDetail> {
  await delay(250)
  return clone(findVersionByNumber(getState(sessionId), artifactType, versionNumber))
}

export async function diffArtifactVersions(
  sessionId: string,
  artifactType: ArtifactType,
  fromVersion: number,
  toVersion: number,
): Promise<ArtifactDiffResponse> {
  await delay()
  const state = getState(sessionId)
  const from = findVersionByNumber(state, artifactType, fromVersion)
  const to = findVersionByNumber(state, artifactType, toVersion)
  const lines = diffLines(from.canonical_text, to.canonical_text)
  return {
    artifact_type: artifactType,
    from_version: fromVersion,
    to_version: toVersion,
    unified_diff: unifiedDiff(lines, `v${fromVersion}`, `v${toVersion}`),
    lines,
  }
}

export async function restoreArtifactVersion(
  sessionId: string,
  artifactType: ArtifactType,
  versionNumber: number,
): Promise<ArtifactVersionDetail> {
  await delay()
  const state = getState(sessionId)
  const source = findVersionByNumber(state, artifactType, versionNumber)
  const head = state.versions[artifactType][state.versions[artifactType].length - 1] as ArtifactVersionDetail | undefined
  if (head && head.version_id === source.version_id) {
    conflict(`Version ${versionNumber} is already the latest version.`)
  }
  return clone(addVersion(sessionId, state, artifactType, {
    source_action: 'restored',
    content: clone(source.content),
    canonical_text: source.canonical_text,
    validation: source.validation ? clone(source.validation) : null,
    parent_version_id: head?.version_id ?? null,
    restored_from_version_id: source.version_id,
  }))
}
