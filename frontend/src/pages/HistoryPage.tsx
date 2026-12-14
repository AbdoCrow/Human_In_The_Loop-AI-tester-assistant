/**
 * Phase 2 Version History, Text Diff & Telemetry Page.
 *
 * Owner: Member 4 (Frontend User Interface, Diff/Telemetry & End-to-End Testing Lead)
 *
 * - Version timelines for both `test_plan` and `playwright_code` artifacts.
 * - Two-version picker, colour-coded unified / side-by-side text diff viewer,
 *   and a non-destructive "Restore Version" action.
 * - Model vs. Execution Telemetry Dashboard: per-call tokens, estimated/reused
 *   badges, session and page average model response time, and separate browser
 *   execution statistics.
 */

import { useState } from 'react'
import {
  approveArtifactVersion,
  diffArtifactVersions,
  getUsage,
  listArtifactVersions,
  listExecutionRuns,
  restoreArtifactVersion,
} from '../api/phase2Client'
import { DiffViewer } from '../components/DiffViewer'
import { EmptyState } from '../components/EmptyState'
import { StatusBadge } from '../components/StatusBadge'
import { useAsyncData } from '../hooks/useAsyncData'
import type {
  ArtifactType,
  ExecutionRunSummary,
  ExecutionTelemetrySummary,
  ModelUsageSummary,
} from '../phase2Types'
import { formatInspectionTime } from '../utils/inspection'
import {
  approvalLabels,
  errorMessage,
  formatDuration,
  formatNumber,
  sourceActionLabels,
} from '../utils/phase2Format'

interface HistoryPageProps {
  sessionId: string | null
  suiteId: string | null
  inspectionId: string | null
}

const artifactLabels: Record<ArtifactType, string> = {
  test_plan: 'Test plan',
  playwright_code: 'Playwright code',
}

/** Fallback when the usage response has no `execution` summary. */
function summarizeRuns(runs: ExecutionRunSummary[]): ExecutionTelemetrySummary {
  const durations = runs.map((run) => run.execution_duration_ms)
  const total = durations.reduce((sum, value) => sum + value, 0)
  return {
    run_count: runs.length,
    passed_run_count: runs.filter((run) => run.status === 'passed').length,
    failed_run_count: runs.filter((run) => run.status === 'failed').length,
    error_run_count: runs.filter((run) => run.status === 'error').length,
    timeout_run_count: runs.filter((run) => run.status === 'timeout').length,
    total_case_count: runs.reduce((sum, run) => sum + run.total_count, 0),
    total_execution_duration_ms: total,
    average_execution_duration_ms: runs.length ? total / runs.length : null,
    max_execution_duration_ms: runs.length ? Math.max(...durations) : null,
  }
}

function ModelSummary({ title, summary }: { title: string; summary: ModelUsageSummary | null }) {
  return (
    <div className="stat-card">
      <h4>{title}</h4>
      {summary ? (
        <dl className="stat-list">
          <div><dt>Average model response time</dt><dd>{formatDuration(summary.average_response_time_ms)}</dd></div>
          <div><dt>Model calls</dt><dd>{summary.fresh_call_count} new · {summary.reused_call_count} reused</dd></div>
          <div>
            <dt>Total tokens</dt>
            <dd>
              {formatNumber(summary.total_tokens)}
              {summary.tokens_estimated && <> <StatusBadge tone="warning">estimated</StatusBadge></>}
            </dd>
          </div>
        </dl>
      ) : (
        <p className="muted-note">No data.</p>
      )}
    </div>
  )
}

function VersionHistory({ sessionId, suiteId }: { sessionId: string; suiteId: string | null }) {
  const [artifactType, setArtifactType] = useState<ArtifactType>('playwright_code')
  const [revision, setRevision] = useState(0)
  const [fromVersion, setFromVersion] = useState<number | null>(null)
  const [toVersion, setToVersion] = useState<number | null>(null)
  const [isRestoring, setIsRestoring] = useState(false)
  const [message, setMessage] = useState<{ text: string; isError: boolean } | null>(null)

  const versions = useAsyncData(
    `history-versions:${sessionId}:${artifactType}:${revision}`,
    (signal) => listArtifactVersions(sessionId, artifactType, suiteId, signal),
  )
  const list = versions.data ?? []
  const latest = list[list.length - 1] ?? null
  const to = toVersion ?? latest?.version_number ?? null
  const from = fromVersion ?? (to && to > 1 ? to - 1 : null)
  const canCompare = from !== null && to !== null && from !== to

  const diff = useAsyncData(
    canCompare ? `history-diff:${sessionId}:${artifactType}:${from}:${to}:${revision}` : null,
    (signal) => diffArtifactVersions(sessionId, artifactType, from!, to!, latest?.suite_id, signal),
  )

  function versionNumberOf(versionId: string | null): number | null {
    return list.find((item) => item.version_id === versionId)?.version_number ?? null
  }

  async function handleDecision(versionNumber: number, decision: 'approve' | 'reject') {
    setIsRestoring(true)
    setMessage(null)
    try {
      await approveArtifactVersion(sessionId, 'test_plan', versionNumber, decision, suiteId)
      setRevision((value) => value + 1)
      setMessage({
        text: decision === 'approve'
          ? `Test plan v${versionNumber} is approved. Generate code from it in Code review.`
          : `Test plan v${versionNumber} was rejected.`,
        isError: false,
      })
    } catch (error) {
      setMessage({ text: errorMessage(error), isError: true })
    } finally {
      setIsRestoring(false)
    }
  }

  async function handleRestore(versionNumber: number) {
    setIsRestoring(true)
    setMessage(null)
    try {
      const restored = await restoreArtifactVersion(sessionId, artifactType, versionNumber, latest?.suite_id)
      setFromVersion(null)
      setToVersion(null)
      setRevision((value) => value + 1)
      setMessage({
        text: `Restored v${versionNumber} as the new v${restored.version_number}. Nothing was deleted; ` +
          (artifactType === 'test_plan'
            ? 'approve it below before use.'
            : 'review and approve it in Code review.'),
        isError: false,
      })
    } catch (error) {
      setMessage({ text: errorMessage(error), isError: true })
    } finally {
      setIsRestoring(false)
    }
  }

  return (
    <section className="panel phase2-panel" aria-labelledby="versions-title">
      <div className="panel-heading">
        <h2 id="versions-title">Version history</h2>
        <div className="segmented" role="group" aria-label="Artifact">
          {(Object.keys(artifactLabels) as ArtifactType[]).map((type) => (
            <button
              key={type}
              type="button"
              aria-pressed={artifactType === type}
              onClick={() => {
                setArtifactType(type)
                setFromVersion(null)
                setToVersion(null)
                setMessage(null)
              }}
            >
              {artifactLabels[type]}
            </button>
          ))}
        </div>
      </div>

      {message && (
        <div className={`inline-alert ${message.isError ? 'is-error' : 'is-success'}`} role={message.isError ? 'alert' : 'status'}>
          {message.text}
        </div>
      )}

      {versions.isLoading && !versions.data ? (
        <div className="request-loading" role="status"><span className="loading-spinner" aria-hidden="true" />Loading versions…</div>
      ) : versions.error ? (
        <div className="inline-alert is-error" role="alert">{versions.error}</div>
      ) : list.length === 0 ? (
        <EmptyState icon="history" title={`No ${artifactLabels[artifactType].toLowerCase()} versions yet`} />
      ) : (
        <div className="history-grid">
          <ol className="version-timeline" reversed>
            {[...list].reverse().map((item) => {
              const approval = approvalLabels[item.approval_status]
              const restoredFrom = versionNumberOf(item.restored_from_version_id)
              const isLatest = item.version_id === latest?.version_id
              return (
                <li key={item.version_id} className={isLatest ? 'is-latest' : ''}>
                  <div className="timeline-heading">
                    <strong>v{item.version_number}</strong>
                    <StatusBadge tone={approval.tone}>{approval.label}</StatusBadge>
                    {isLatest && <StatusBadge tone="info">Latest</StatusBadge>}
                  </div>
                  <span className="muted-note">
                    {sourceActionLabels[item.source_action]}
                    {restoredFrom !== null && ` from v${restoredFrom}`}
                    {' · '}
                    <time dateTime={item.created_at}>{formatInspectionTime(item.created_at)}</time>
                  </span>
                  <div className="timeline-actions">
                    <button
                      type="button"
                      className="text-button"
                      onClick={() => {
                        setToVersion(item.version_number)
                        setFromVersion(item.version_number > 1 ? item.version_number - 1 : null)
                      }}
                    >
                      Compare with previous
                    </button>
                    {artifactType === 'test_plan' && item.approval_status === 'pending_review' && (
                      <>
                        <button type="button" className="text-button" disabled={isRestoring}
                          onClick={() => void handleDecision(item.version_number, 'approve')}>
                          Approve plan
                        </button>
                        <button type="button" className="text-button" disabled={isRestoring}
                          onClick={() => void handleDecision(item.version_number, 'reject')}>
                          Reject
                        </button>
                      </>
                    )}
                    {!isLatest && (
                      <button
                        type="button"
                        className="text-button"
                        disabled={isRestoring}
                        onClick={() => void handleRestore(item.version_number)}
                      >
                        Restore Version
                      </button>
                    )}
                  </div>
                </li>
              )
            })}
          </ol>

          <div className="compare-panel">
            <div className="compare-pickers">
              <label>
                From
                <select value={from ?? ''} onChange={(event) => setFromVersion(Number(event.target.value))}>
                  <option value="" disabled>Pick a version</option>
                  {list.map((item) => <option key={item.version_id} value={item.version_number}>v{item.version_number}</option>)}
                </select>
              </label>
              <label>
                To
                <select value={to ?? ''} onChange={(event) => setToVersion(Number(event.target.value))}>
                  {list.map((item) => <option key={item.version_id} value={item.version_number}>v{item.version_number}</option>)}
                </select>
              </label>
            </div>
            {!canCompare ? (
              <p className="muted-note">Pick two different versions to compare.</p>
            ) : diff.isLoading ? (
              <div className="request-loading" role="status"><span className="loading-spinner" aria-hidden="true" />Comparing…</div>
            ) : diff.error ? (
              <div className="inline-alert is-error" role="alert">{diff.error}</div>
            ) : diff.data ? (
              <DiffViewer lines={diff.data.lines} fromLabel={`v${diff.data.from_version}`} toLabel={`v${diff.data.to_version}`} />
            ) : null}
          </div>
        </div>
      )}
    </section>
  )
}

function TelemetryDashboard({ sessionId, inspectionId }: { sessionId: string; inspectionId: string | null }) {
  const sessionUsage = useAsyncData(`usage:${sessionId}`, (signal) => getUsage(sessionId, null, signal))
  const pageUsage = useAsyncData(
    inspectionId ? `usage:${sessionId}:${inspectionId}` : null,
    (signal) => getUsage(sessionId, inspectionId, signal),
  )
  const runs = useAsyncData(`telemetry-runs:${sessionId}`, (signal) => listExecutionRuns(sessionId, signal))

  const usage = sessionUsage.data
  const execution = usage?.execution ?? (runs.data ? summarizeRuns(runs.data) : null)
  const roles = Object.entries(usage?.summary_by_agent_role ?? {})

  return (
    <section className="panel phase2-panel" aria-labelledby="telemetry-title">
      <div className="panel-heading">
        <h2 id="telemetry-title">Model vs. execution telemetry</h2>
        <button
          type="button"
          className="button button-secondary button-small"
          onClick={() => {
            sessionUsage.reload()
            pageUsage.reload()
            runs.reload()
          }}
        >
          Refresh
        </button>
      </div>
      <p className="muted-note">
        Model response time and browser execution time are measured separately and never added together.
      </p>

      <div className="telemetry-grid">
        <section className="telemetry-section" aria-labelledby="model-telemetry-title">
          <h3 id="model-telemetry-title">Model</h3>
          {sessionUsage.error ? (
            <div className="inline-alert is-error" role="alert">{sessionUsage.error}</div>
          ) : !usage ? (
            <p className="muted-note">{sessionUsage.isLoading ? 'Loading model usage…' : 'No data.'}</p>
          ) : (
            <>
              <div className="stat-cards">
                <ModelSummary title="This session" summary={usage.summary} />
                <ModelSummary title="Current page" summary={inspectionId ? pageUsage.data?.summary ?? null : null} />
                {roles.map(([role, summary]) => (
                  <ModelSummary key={role} title={`Agent: ${role}`} summary={summary} />
                ))}
              </div>
              {usage.calls.length === 0 ? (
                <p className="muted-note">No model calls yet.</p>
              ) : (
                <div className="data-table-wrap">
                  <table className="data-table">
                    <caption>Model calls</caption>
                    <thead>
                      <tr><th>Time</th><th>Purpose</th><th>Model</th><th>Tokens</th><th>Response time</th></tr>
                    </thead>
                    <tbody>
                      {[...usage.calls].reverse().map((call) => (
                        <tr key={call.call_id}>
                          <td><time dateTime={call.created_at}>{formatInspectionTime(call.created_at)}</time></td>
                          <td>
                            {call.agent_role && <StatusBadge tone="info">{call.agent_role}</StatusBadge>} {call.purpose ?? '—'}
                          </td>
                          <td>{call.model}{call.setup && <div className="cell-note">{call.setup}</div>}</td>
                          <td>
                            {formatNumber(call.total_tokens)}
                            {call.tokens_estimated && <> <StatusBadge tone="warning">estimated</StatusBadge></>}
                            {call.reused && <> <StatusBadge tone="neutral">reused</StatusBadge></>}
                          </td>
                          <td>{formatDuration(call.response_time_ms)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </section>

        <section className="telemetry-section" aria-labelledby="execution-telemetry-title">
          <h3 id="execution-telemetry-title">Browser execution</h3>
          {runs.error && !usage?.execution ? (
            <div className="inline-alert is-error" role="alert">{runs.error}</div>
          ) : !execution ? (
            <p className="muted-note">Loading runs…</p>
          ) : execution.run_count === 0 ? (
            <p className="muted-note">No test runs yet.</p>
          ) : (
            <div className="stat-card">
              <dl className="stat-list">
                <div><dt>Runs</dt><dd>{execution.run_count} ({execution.passed_run_count} passed · {execution.failed_run_count} failed · {execution.error_run_count + execution.timeout_run_count} error/timeout)</dd></div>
                <div><dt>Test cases run</dt><dd>{execution.total_case_count}</dd></div>
                <div><dt>Average browser time per run</dt><dd>{formatDuration(execution.average_execution_duration_ms)}</dd></div>
                <div><dt>Longest run</dt><dd>{formatDuration(execution.max_execution_duration_ms)}</dd></div>
                <div><dt>Total browser time</dt><dd>{formatDuration(execution.total_execution_duration_ms)}</dd></div>
              </dl>
            </div>
          )}
        </section>
      </div>
    </section>
  )
}

export default function HistoryPage({ sessionId, suiteId, inspectionId }: HistoryPageProps) {
  if (!sessionId) {
    return (
      <div className="panel phase2-panel">
        <EmptyState icon="history" title="No session yet" description="Inspect a page to start a session." />
      </div>
    )
  }

  return (
    <>
      <VersionHistory sessionId={sessionId} suiteId={suiteId} />
      <TelemetryDashboard sessionId={sessionId} inspectionId={inspectionId} />
    </>
  )
}
