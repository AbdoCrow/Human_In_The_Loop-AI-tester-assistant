/**
 * API client wrappers for Phase 2 endpoints (code review, isolated runs,
 * assisted maintenance, and artifact versioning/diffs/restore).
 *
 * Owner: Member 4 (Frontend User Interface, Diff/Telemetry & End-to-End Testing Lead)
 *
 * Every function goes through the shared `requestJson` helper in `client.ts`
 * (timeouts, abort signals, error messages) and validates the response shape
 * with the readers in `validation/phase2Responses.ts` before handing it to the UI.
 *
 * Version numbers belong to a test suite (one testing goal on one page). Calls
 * that address a version by number take an optional `suiteId`; without one they
 * use the session's newest suite, i.e. the goal the tester approved last.
 */

import type {
  ArtifactDiffResponse,
  ArtifactType,
  ArtifactVersionDetail,
  ArtifactVersionSummary,
  CodeEditPayload,
  ExecutionRunDetail,
  ExecutionRunSummary,
  MaintenanceReportResponse,
  SuiteSummary,
  UsageResponse,
} from '../phase2Types'
import { invalid } from '../validation/guards'
import {
  expectSession,
  readArtifactDiff,
  readArtifactVersionDetail,
  readArtifactVersionSummary,
  readExecutionRunDetail,
  readExecutionRunSummary,
  readMaintenanceReport,
  readSuiteSummary,
  readUsageResponse,
} from '../validation/phase2Responses'
import { ApiError, requestJson, sessionPath } from './client'

/** LLM-backed calls (code generation / revision) can take a while. */
const codeGenerationTimeoutMs = 200_000
/** Isolated Playwright runs and rescans launch real browsers. */
const executionTimeoutMs = 300_000
const rescanTimeoutMs = 120_000

// ─── Test suites ─────────────────────────────────────────────────────────────

/** Test suites of the session, oldest first. */
export async function listTestSuites(
  sessionId: string,
  signal?: AbortSignal,
): Promise<SuiteSummary[]> {
  const response = await requestJson(sessionPath(sessionId, '/suites'), { signal })
  if (!Array.isArray(response)) invalid('test suite list')
  return response.map((item) => expectSession(readSuiteSummary(item), sessionId))
}

/**
 * `?suite_id=…` for the given suite, or for the newest one when none is given.
 * Empty while the session has no suites (the backend then returns no versions).
 */
async function suiteQuery(
  sessionId: string,
  suiteId: string | null | undefined,
  signal?: AbortSignal,
): Promise<URLSearchParams> {
  const query = new URLSearchParams()
  let resolved = suiteId
  if (!resolved) {
    const suites = await listTestSuites(sessionId, signal)
    resolved = suites[suites.length - 1]?.suite_id
  }
  if (resolved) query.set('suite_id', resolved)
  return query
}

function withQuery(path: string, query: URLSearchParams): string {
  const text = query.toString()
  return text ? `${path}?${text}` : path
}

// ─── Code generation & review ────────────────────────────────────────────────

export async function generateCode(
  sessionId: string,
  planVersionId: string,
  signal?: AbortSignal,
): Promise<ArtifactVersionDetail> {
  const response = await requestJson(sessionPath(sessionId, '/code/generate'), {
    method: 'POST',
    body: { plan_version_id: planVersionId },
    signal,
    timeoutMs: codeGenerationTimeoutMs,
  })
  const version = expectSession(readArtifactVersionDetail(response), sessionId)
  if (version.artifact_type !== 'playwright_code') invalid('generated code version')
  return version
}

export async function reviseCode(
  sessionId: string,
  codeVersionId: string,
  feedback: string,
  executionRunId?: string,
  signal?: AbortSignal,
): Promise<ArtifactVersionDetail> {
  const response = await requestJson(sessionPath(sessionId, '/code/revise'), {
    method: 'POST',
    body: {
      code_version_id: codeVersionId,
      feedback,
      execution_run_id: executionRunId ?? null,
    },
    signal,
    timeoutMs: codeGenerationTimeoutMs,
  })
  const version = expectSession(readArtifactVersionDetail(response), sessionId)
  if (version.artifact_type !== 'playwright_code') invalid('revised code version')
  return version
}

export async function approveCodeVersion(
  sessionId: string,
  versionNumber: number,
  decision: 'approve' | 'reject',
  suiteId?: string | null,
  signal?: AbortSignal,
): Promise<ArtifactVersionDetail> {
  const query = await suiteQuery(sessionId, suiteId, signal)
  const response = await requestJson(
    withQuery(
      sessionPath(sessionId, `/code/versions/${encodeURIComponent(versionNumber)}/approve`),
      query,
    ),
    { method: 'POST', body: { decision }, signal },
  )
  const version = expectSession(readArtifactVersionDetail(response), sessionId)
  if (version.artifact_type !== 'playwright_code' || version.version_number !== versionNumber) {
    throw new ApiError('The API returned a different code version than the one reviewed.')
  }
  return version
}

export async function editCodeVersion(
  sessionId: string,
  versionNumber: number,
  edit: CodeEditPayload,
  suiteId?: string | null,
  signal?: AbortSignal,
): Promise<ArtifactVersionDetail> {
  const query = await suiteQuery(sessionId, suiteId, signal)
  const response = await requestJson(
    withQuery(
      sessionPath(sessionId, `/code/versions/${encodeURIComponent(versionNumber)}/edit`),
      query,
    ),
    {
      method: 'POST',
      body: {
        page_object_code: edit.page_object_code,
        test_spec_code: edit.test_spec_code,
        element_bindings: edit.element_bindings ?? {},
      },
      signal,
    },
  )
  const version = expectSession(readArtifactVersionDetail(response), sessionId)
  if (version.artifact_type !== 'playwright_code') invalid('edited code version')
  return version
}

// ─── Isolated execution ──────────────────────────────────────────────────────

export async function runApprovedTests(
  sessionId: string,
  codeVersionId: string,
  testIds?: string[],
  signal?: AbortSignal,
): Promise<ExecutionRunDetail> {
  const response = await requestJson(sessionPath(sessionId, '/executions'), {
    method: 'POST',
    body: { code_version_id: codeVersionId, test_ids: testIds?.length ? testIds : null },
    signal,
    timeoutMs: executionTimeoutMs,
  })
  const run = expectSession(readExecutionRunDetail(response), sessionId)
  if (run.code_version_id !== codeVersionId) {
    throw new ApiError('The API ran a different code version than the one approved.')
  }
  return run
}

export async function listExecutionRuns(
  sessionId: string,
  signal?: AbortSignal,
): Promise<ExecutionRunSummary[]> {
  const response = await requestJson(sessionPath(sessionId, '/executions'), { signal })
  if (!Array.isArray(response)) invalid('execution run list')
  return response.map((item) => expectSession(readExecutionRunSummary(item), sessionId))
}

export async function getExecutionRun(
  sessionId: string,
  runId: string,
  signal?: AbortSignal,
): Promise<ExecutionRunDetail> {
  const response = await requestJson(
    sessionPath(sessionId, `/executions/${encodeURIComponent(runId)}`),
    { signal },
  )
  const run = expectSession(readExecutionRunDetail(response), sessionId)
  if (run.run_id !== runId) invalid('execution run ID')
  return run
}

// ─── Assisted maintenance ────────────────────────────────────────────────────

export async function rescanForMaintenance(
  sessionId: string,
  codeVersionId: string,
  url?: string,
  signal?: AbortSignal,
): Promise<MaintenanceReportResponse> {
  const response = await requestJson(sessionPath(sessionId, '/maintenance/rescan'), {
    method: 'POST',
    body: { code_version_id: codeVersionId, url: url?.trim() || null },
    signal,
    timeoutMs: rescanTimeoutMs,
  })
  return expectSession(readMaintenanceReport(response), sessionId)
}

export async function clarifyMaintenanceReport(
  sessionId: string,
  reportId: string,
  selections: Array<{
    baseline_element_id: string
    selected_rescan_element_id?: string | null
    guidance?: string | null
  }>,
  signal?: AbortSignal,
): Promise<MaintenanceReportResponse> {
  const response = await requestJson(
    sessionPath(sessionId, `/maintenance/${encodeURIComponent(reportId)}/clarify`),
    {
      method: 'POST',
      body: {
        selections: selections.map((selection) => ({
          baseline_element_id: selection.baseline_element_id,
          selected_rescan_element_id: selection.selected_rescan_element_id ?? null,
          guidance: selection.guidance?.trim() || null,
        })),
      },
      signal,
      timeoutMs: codeGenerationTimeoutMs,
    },
  )
  const report = expectSession(readMaintenanceReport(response), sessionId)
  if (report.report_id !== reportId) invalid('maintenance report ID')
  return report
}

export async function decideMaintenanceRepair(
  sessionId: string,
  reportId: string,
  decision: 'approve_repair' | 'reject_repair',
  signal?: AbortSignal,
): Promise<MaintenanceReportResponse> {
  const response = await requestJson(
    sessionPath(sessionId, `/maintenance/${encodeURIComponent(reportId)}/decision`),
    { method: 'POST', body: { decision }, signal },
  )
  const report = expectSession(readMaintenanceReport(response), sessionId)
  if (report.report_id !== reportId) invalid('maintenance report ID')
  return report
}

// ─── Artifact versioning, diffs & restore ────────────────────────────────────

export async function listArtifactVersions(
  sessionId: string,
  artifactType: ArtifactType,
  suiteId?: string | null,
  signal?: AbortSignal,
): Promise<ArtifactVersionSummary[]> {
  const query = await suiteQuery(sessionId, suiteId, signal)
  const response = await requestJson(
    withQuery(
      sessionPath(sessionId, `/artifacts/${encodeURIComponent(artifactType)}/versions`),
      query,
    ),
    { signal },
  )
  if (!Array.isArray(response)) invalid('version list')
  const versions = response.map((item) => {
    const version = expectSession(readArtifactVersionSummary(item), sessionId)
    if (version.artifact_type !== artifactType) invalid('version list')
    return version
  })
  // The API lists newest first; the pages expect oldest first.
  return versions.sort((a, b) => a.version_number - b.version_number)
}

export async function getArtifactVersion(
  sessionId: string,
  artifactType: ArtifactType,
  versionNumber: number,
  suiteId?: string | null,
  signal?: AbortSignal,
): Promise<ArtifactVersionDetail> {
  const query = await suiteQuery(sessionId, suiteId, signal)
  const response = await requestJson(
    withQuery(
      sessionPath(
        sessionId,
        `/artifacts/${encodeURIComponent(artifactType)}/versions/${encodeURIComponent(versionNumber)}`,
      ),
      query,
    ),
    { signal },
  )
  const version = expectSession(readArtifactVersionDetail(response), sessionId)
  if (version.artifact_type !== artifactType || version.version_number !== versionNumber) {
    throw new ApiError('The API returned a different version than requested.')
  }
  return version
}

export async function diffArtifactVersions(
  sessionId: string,
  artifactType: ArtifactType,
  fromVersion: number,
  toVersion: number,
  suiteId?: string | null,
  signal?: AbortSignal,
): Promise<ArtifactDiffResponse> {
  const query = await suiteQuery(sessionId, suiteId, signal)
  query.set('from_version', String(fromVersion))
  query.set('to_version', String(toVersion))
  // Every line, so the side-by-side view can show whole files.
  query.set('full', 'true')
  const response = await requestJson(
    withQuery(sessionPath(sessionId, `/artifacts/${encodeURIComponent(artifactType)}/diff`), query),
    { signal },
  )
  const diff = readArtifactDiff(response)
  if (diff.artifact_type !== artifactType || diff.from_version !== fromVersion ||
    diff.to_version !== toVersion) {
    throw new ApiError('The API returned a diff for different versions than requested.')
  }
  return diff
}

/** Approval gate for any artifact type, e.g. a restored test plan. */
export async function approveArtifactVersion(
  sessionId: string,
  artifactType: ArtifactType,
  versionNumber: number,
  decision: 'approve' | 'reject',
  suiteId?: string | null,
  signal?: AbortSignal,
): Promise<ArtifactVersionDetail> {
  const query = await suiteQuery(sessionId, suiteId, signal)
  const response = await requestJson(
    withQuery(
      sessionPath(
        sessionId,
        `/artifacts/${encodeURIComponent(artifactType)}/versions/${encodeURIComponent(versionNumber)}/approve`,
      ),
      query,
    ),
    { method: 'POST', body: { decision }, signal },
  )
  const version = expectSession(readArtifactVersionDetail(response), sessionId)
  if (version.artifact_type !== artifactType || version.version_number !== versionNumber) {
    throw new ApiError('The API returned a different version than the one reviewed.')
  }
  return version
}

export async function restoreArtifactVersion(
  sessionId: string,
  artifactType: ArtifactType,
  versionNumber: number,
  suiteId?: string | null,
  signal?: AbortSignal,
): Promise<ArtifactVersionDetail> {
  const query = await suiteQuery(sessionId, suiteId, signal)
  const response = await requestJson(
    withQuery(
      sessionPath(
        sessionId,
        `/artifacts/${encodeURIComponent(artifactType)}/versions/${encodeURIComponent(versionNumber)}/restore`,
      ),
      query,
    ),
    { method: 'POST', signal },
  )
  const version = expectSession(readArtifactVersionDetail(response), sessionId)
  if (version.artifact_type !== artifactType) invalid('restored version')
  return version
}

// ─── Telemetry ───────────────────────────────────────────────────────────────

/** Model usage and execution timing for the session (or one inspected page). */
export async function getUsage(
  sessionId: string,
  inspectionId?: string | null,
  signal?: AbortSignal,
): Promise<UsageResponse> {
  const query = inspectionId ? `?inspection_id=${encodeURIComponent(inspectionId)}` : ''
  const response = await requestJson(sessionPath(sessionId, `/usage${query}`), { signal })
  return readUsageResponse(response)
}
