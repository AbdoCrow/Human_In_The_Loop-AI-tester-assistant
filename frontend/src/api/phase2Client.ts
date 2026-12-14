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
 * MOCK MODE (temporary)
 * The real Phase 2 routes live on the unmerged `storage-phase2` branch; on this
 * branch they still return 501. Until it is merged, each function first checks
 * `USE_PHASE2_MOCKS` and answers from `src/mocks/phase2Mocks.ts`.
 * - Call the real backend: set `VITE_PHASE2_MOCKS=false` in `frontend/.env.local`.
 * - After the merge: delete `src/mocks/` and every block marked `MOCK(Phase 2)`.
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
  readUsageResponse,
} from '../validation/phase2Responses'
import { ApiError, requestJson, sessionPath } from './client'
// ─── MOCK(Phase 2): remove this import once `storage-phase2` is merged ───
import * as phase2Mocks from '../mocks/phase2Mocks'

// ─── MOCK(Phase 2): remove this flag once `storage-phase2` is merged ───
/** Mocks are on unless `VITE_PHASE2_MOCKS` is explicitly `"false"`. */
export const USE_PHASE2_MOCKS: boolean =
  String(import.meta.env.VITE_PHASE2_MOCKS ?? 'true').trim().toLowerCase() !== 'false'

/** LLM-backed calls (code generation / revision) can take a while. */
const codeGenerationTimeoutMs = 200_000
/** Isolated Playwright runs and rescans launch real browsers. */
const executionTimeoutMs = 300_000
const rescanTimeoutMs = 120_000

// ─── Code generation & review ────────────────────────────────────────────────

export async function generateCode(
  sessionId: string,
  planVersionId: string,
  signal?: AbortSignal,
): Promise<ArtifactVersionDetail> {
  // ─── MOCK(Phase 2) ───
  if (USE_PHASE2_MOCKS) return phase2Mocks.generateCode(sessionId, planVersionId)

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
  // ─── MOCK(Phase 2) ───
  if (USE_PHASE2_MOCKS) {
    return phase2Mocks.reviseCode(sessionId, codeVersionId, feedback, executionRunId)
  }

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
  signal?: AbortSignal,
): Promise<ArtifactVersionDetail> {
  // ─── MOCK(Phase 2) ───
  if (USE_PHASE2_MOCKS) return phase2Mocks.approveCodeVersion(sessionId, versionNumber, decision)

  const response = await requestJson(
    sessionPath(sessionId, `/code/versions/${encodeURIComponent(versionNumber)}/approve`),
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
  signal?: AbortSignal,
): Promise<ArtifactVersionDetail> {
  // ─── MOCK(Phase 2) ───
  if (USE_PHASE2_MOCKS) return phase2Mocks.editCodeVersion(sessionId, versionNumber, edit)

  const response = await requestJson(
    sessionPath(sessionId, `/code/versions/${encodeURIComponent(versionNumber)}/edit`),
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
  // ─── MOCK(Phase 2) ───
  if (USE_PHASE2_MOCKS) return phase2Mocks.runApprovedTests(sessionId, codeVersionId, testIds)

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
  // ─── MOCK(Phase 2) ───
  if (USE_PHASE2_MOCKS) return phase2Mocks.listExecutionRuns(sessionId)

  const response = await requestJson(sessionPath(sessionId, '/executions'), { signal })
  if (!Array.isArray(response)) invalid('execution run list')
  return response.map((item) => expectSession(readExecutionRunSummary(item), sessionId))
}

export async function getExecutionRun(
  sessionId: string,
  runId: string,
  signal?: AbortSignal,
): Promise<ExecutionRunDetail> {
  // ─── MOCK(Phase 2) ───
  if (USE_PHASE2_MOCKS) return phase2Mocks.getExecutionRun(sessionId, runId)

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
  // ─── MOCK(Phase 2) ───
  if (USE_PHASE2_MOCKS) return phase2Mocks.rescanForMaintenance(sessionId, codeVersionId, url)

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
  // ─── MOCK(Phase 2) ───
  if (USE_PHASE2_MOCKS) return phase2Mocks.clarifyMaintenanceReport(sessionId, reportId, selections)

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
  // ─── MOCK(Phase 2) ───
  if (USE_PHASE2_MOCKS) return phase2Mocks.decideMaintenanceRepair(sessionId, reportId, decision)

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
  signal?: AbortSignal,
): Promise<ArtifactVersionSummary[]> {
  // ─── MOCK(Phase 2) ───
  if (USE_PHASE2_MOCKS) return phase2Mocks.listArtifactVersions(sessionId, artifactType)

  const response = await requestJson(
    sessionPath(sessionId, `/artifacts/${encodeURIComponent(artifactType)}/versions`),
    { signal },
  )
  if (!Array.isArray(response)) invalid('version list')
  return response.map((item) => {
    const version = expectSession(readArtifactVersionSummary(item), sessionId)
    if (version.artifact_type !== artifactType) invalid('version list')
    return version
  })
}

export async function getArtifactVersion(
  sessionId: string,
  artifactType: ArtifactType,
  versionNumber: number,
  signal?: AbortSignal,
): Promise<ArtifactVersionDetail> {
  // ─── MOCK(Phase 2) ───
  if (USE_PHASE2_MOCKS) {
    return phase2Mocks.getArtifactVersion(sessionId, artifactType, versionNumber)
  }

  const response = await requestJson(
    sessionPath(
      sessionId,
      `/artifacts/${encodeURIComponent(artifactType)}/versions/${encodeURIComponent(versionNumber)}`,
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
  signal?: AbortSignal,
): Promise<ArtifactDiffResponse> {
  // ─── MOCK(Phase 2) ───
  if (USE_PHASE2_MOCKS) {
    return phase2Mocks.diffArtifactVersions(sessionId, artifactType, fromVersion, toVersion)
  }

  const query = new URLSearchParams({
    from_version: String(fromVersion),
    to_version: String(toVersion),
    // Every line, so the side-by-side view can show whole files.
    full: 'true',
  })
  const response = await requestJson(
    sessionPath(sessionId, `/artifacts/${encodeURIComponent(artifactType)}/diff?${query}`),
    { signal },
  )
  const diff = readArtifactDiff(response)
  if (diff.artifact_type !== artifactType || diff.from_version !== fromVersion ||
    diff.to_version !== toVersion) {
    throw new ApiError('The API returned a diff for different versions than requested.')
  }
  return diff
}

export async function restoreArtifactVersion(
  sessionId: string,
  artifactType: ArtifactType,
  versionNumber: number,
  signal?: AbortSignal,
): Promise<ArtifactVersionDetail> {
  // ─── MOCK(Phase 2) ───
  if (USE_PHASE2_MOCKS) {
    return phase2Mocks.restoreArtifactVersion(sessionId, artifactType, versionNumber)
  }

  const response = await requestJson(
    sessionPath(
      sessionId,
      `/artifacts/${encodeURIComponent(artifactType)}/versions/${encodeURIComponent(versionNumber)}/restore`,
    ),
    { method: 'POST', signal },
  )
  const version = expectSession(readArtifactVersionDetail(response), sessionId)
  if (version.artifact_type !== artifactType) invalid('restored version')
  return version
}

// ─── Telemetry ───────────────────────────────────────────────────────────────

/**
 * Model usage for the session (or one inspected page). This endpoint already
 * exists on this branch, so it is never mocked. Its `execution` field only
 * arrives after the `storage-phase2` merge; until then it is `null`.
 */
export async function getUsage(
  sessionId: string,
  inspectionId?: string | null,
  signal?: AbortSignal,
): Promise<UsageResponse> {
  const query = inspectionId ? `?inspection_id=${encodeURIComponent(inspectionId)}` : ''
  const response = await requestJson(sessionPath(sessionId, `/usage${query}`), { signal })
  return readUsageResponse(response)
}
