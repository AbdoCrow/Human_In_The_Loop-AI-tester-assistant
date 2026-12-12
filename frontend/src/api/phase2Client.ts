/**
 * Starter API client wrappers for Phase 2 endpoints (code review, isolated runs,
 * assisted maintenance, and artifact versioning/diffs/restore).
 *
 * Owner: Member 4 (Frontend User Interface, Diff/Telemetry & End-to-End Testing Lead)
 *
 * TODO(Member 4):
 * - Wire each function below to the shared HTTP helper in `frontend/src/api/client.ts`
 *   (or merge directly into `client.ts`) with runtime response validation & timeout handling.
 */

import type {
  ArtifactDiffResponse,
  ArtifactType,
  ArtifactVersionDetail,
  ArtifactVersionSummary,
  ExecutionRunDetail,
  ExecutionRunSummary,
  MaintenanceReportResponse,
} from '../phase2Types'

function notImplemented(name: string): never {
  throw new Error(`TODO(Member 4): implement ${name}`)
}

export async function generateCode(
  _sessionId: string,
  _planVersionId: string,
): Promise<ArtifactVersionDetail> {
  // TODO(Member 4): POST /sessions/{sessionId}/code/generate
  return notImplemented('generateCode')
}

export async function reviseCode(
  _sessionId: string,
  _codeVersionId: string,
  _feedback: string,
  _executionRunId?: string,
): Promise<ArtifactVersionDetail> {
  // TODO(Member 4): POST /sessions/{sessionId}/code/revise
  return notImplemented('reviseCode')
}

export async function approveCodeVersion(
  _sessionId: string,
  _versionNumber: number,
  _decision: 'approve' | 'reject',
): Promise<ArtifactVersionDetail> {
  // TODO(Member 4): POST /sessions/{sessionId}/code/versions/{versionNumber}/approve
  return notImplemented('approveCodeVersion')
}

export async function runApprovedTests(
  _sessionId: string,
  _codeVersionId: string,
  _testIds?: string[],
): Promise<ExecutionRunDetail> {
  // TODO(Member 4): POST /sessions/{sessionId}/executions
  return notImplemented('runApprovedTests')
}

export async function listExecutionRuns(
  _sessionId: string,
): Promise<ExecutionRunSummary[]> {
  // TODO(Member 4): GET /sessions/{sessionId}/executions
  return notImplemented('listExecutionRuns')
}

export async function rescanForMaintenance(
  _sessionId: string,
  _codeVersionId: string,
  _url?: string,
): Promise<MaintenanceReportResponse> {
  // TODO(Member 4): POST /sessions/{sessionId}/maintenance/rescan
  return notImplemented('rescanForMaintenance')
}

export async function clarifyMaintenanceReport(
  _sessionId: string,
  _reportId: string,
  _selections: Array<{
    baseline_element_id: string
    selected_rescan_element_id?: string | null
    guidance?: string | null
  }>,
): Promise<MaintenanceReportResponse> {
  // TODO(Member 4): POST /sessions/{sessionId}/maintenance/{reportId}/clarify
  return notImplemented('clarifyMaintenanceReport')
}

export async function decideMaintenanceRepair(
  _sessionId: string,
  _reportId: string,
  _decision: 'approve_repair' | 'reject_repair',
): Promise<MaintenanceReportResponse> {
  // TODO(Member 4): POST /sessions/{sessionId}/maintenance/{reportId}/decision
  return notImplemented('decideMaintenanceRepair')
}

export async function listArtifactVersions(
  _sessionId: string,
  _artifactType: ArtifactType,
): Promise<ArtifactVersionSummary[]> {
  // TODO(Member 4): GET /sessions/{sessionId}/artifacts/{artifactType}/versions
  return notImplemented('listArtifactVersions')
}

export async function diffArtifactVersions(
  _sessionId: string,
  _artifactType: ArtifactType,
  _fromVersion: number,
  _toVersion: number,
): Promise<ArtifactDiffResponse> {
  // TODO(Member 4): GET /sessions/{sessionId}/artifacts/{artifactType}/diff
  return notImplemented('diffArtifactVersions')
}

export async function restoreArtifactVersion(
  _sessionId: string,
  _artifactType: ArtifactType,
  _versionNumber: number,
): Promise<ArtifactVersionDetail> {
  // TODO(Member 4): POST /sessions/{sessionId}/artifacts/{artifactType}/versions/{versionNumber}/restore
  return notImplemented('restoreArtifactVersion')
}
