/**
 * Phase 2 Test Runs & Execution Review Page.
 *
 * Owner: Member 4 (Frontend User Interface, Diff/Telemetry & End-to-End Testing Lead)
 *
 * - "Run Approved Tests (Visible Browser)" trigger bound to one approved code version.
 * - Per-test pass/fail cards, expandable error tracebacks, and click-to-zoom screenshots.
 * - Browser Execution Time, shown strictly apart from Model Response Time.
 * - "Send Feedback & Revise Test", which leads back to Code Review for re-approval.
 */

import { useEffect, useRef, useState } from 'react'
import {
  getArtifactVersion,
  getExecutionRun,
  listArtifactVersions,
  listExecutionRuns,
  reviseCode,
  runApprovedTests,
} from '../api/phase2Client'
import { EmptyState } from '../components/EmptyState'
import { Icon } from '../components/Icon'
import { NextStepCallout } from '../components/NextStepCallout'
import { StatusBadge } from '../components/StatusBadge'
import { useAsyncData } from '../hooks/useAsyncData'
import { useStoredState } from '../hooks/useStoredState'
import type { ExecutionCaseResult, ExecutionRunDetail } from '../phase2Types'
import { formatInspectionTime } from '../utils/inspection'
import { errorMessage, formatDuration, runStatusLabels } from '../utils/phase2Format'
import type { NavigateTo } from './navigation'

interface TestRunsPageProps {
  sessionId: string | null
  suiteId: string | null
  onNavigate: NavigateTo
}

const noIds: string[] = []

function screenshotSrc(base64: string): string {
  return base64.startsWith('data:') ? base64 : `data:image/png;base64,${base64}`
}

function failureFeedback(run: ExecutionRunDetail): string {
  const failures = run.cases.filter((test) => test.status !== 'passed' && test.status !== 'skipped')
  return failures
    .map((test) => `${test.test_id} (${test.title}) ${test.status}: ${test.error_message ?? 'no error message'}`)
    .join('\n')
}

function ScreenshotZoom({ test, onClose }: { test: ExecutionCaseResult; onClose: () => void }) {
  const dialogRef = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const dialog = dialogRef.current
    if (dialog && !dialog.open) dialog.showModal()
  }, [])

  return (
    <dialog ref={dialogRef} className="screenshot-dialog" onClose={onClose} onClick={(event) => {
      if (event.target === event.currentTarget) dialogRef.current?.close()
    }}>
      <div className="screenshot-dialog-heading">
        <strong>{test.test_id} — {test.title}</strong>
        <button type="button" className="icon-button" aria-label="Close screenshot" onClick={() => dialogRef.current?.close()}>
          ×
        </button>
      </div>
      <img src={screenshotSrc(test.screenshot_base64!)} alt={`Full-size screenshot of ${test.test_id} at failure`} />
    </dialog>
  )
}

function CaseCard({ test, onZoom }: { test: ExecutionCaseResult; onZoom: () => void }) {
  const status = runStatusLabels[test.status]
  return (
    <article className={`run-case tone-border-${status.tone}`}>
      <div className="run-case-heading">
        <StatusBadge tone={status.tone}>{status.label}</StatusBadge>
        <strong>{test.test_id}</strong>
        <span className="run-case-title">{test.title}</span>
        <span className="run-case-time" title="Browser execution time">{formatDuration(test.duration_ms)}</span>
      </div>
      {test.error_message && <p className="run-case-error">{test.error_message}</p>}
      {test.traceback && (
        <details className="run-case-traceback">
          <summary>Show traceback</summary>
          <pre>{test.traceback}</pre>
        </details>
      )}
      {test.screenshot_base64 && (
        <button type="button" className="screenshot-thumb" onClick={onZoom} aria-label={`Enlarge screenshot of ${test.test_id}`}>
          <img src={screenshotSrc(test.screenshot_base64)} alt="" />
          <span>Click to zoom</span>
        </button>
      )}
    </article>
  )
}

export default function TestRunsPage({ sessionId, suiteId, onNavigate }: TestRunsPageProps) {
  const scope = `runs:${sessionId}:${suiteId}`
  const [revision, setRevision] = useStoredState(`${scope}:revision`, 0)
  const [selectedVersionId, setSelectedVersionId] = useStoredState<string | null>(`${scope}:version`, null)
  const [selectedRunId, setSelectedRunId] = useStoredState<string | null>(`${scope}:run`, null)
  const [isRunning, setIsRunning] = useStoredState(`${scope}:running`, false)
  const [isRevising, setIsRevising] = useStoredState(`${scope}:revising`, false)
  const [actionError, setActionError] = useStoredState<string | null>(`${scope}:error`, null)
  const [feedback, setFeedback] = useStoredState<string | null>(`${scope}:feedback`, null)
  const [zoomed, setZoomed] = useState<ExecutionCaseResult | null>(null)

  const versions = useAsyncData(
    sessionId ? `run-versions:${sessionId}:${revision}` : null,
    (signal) => listArtifactVersions(sessionId!, 'playwright_code', suiteId, signal),
  )
  const approved = (versions.data ?? []).filter((item) => item.approval_status === 'approved')
  const latestApproved = approved[approved.length - 1] ?? null
  const codeVersion = approved.find((item) => item.version_id === selectedVersionId) ?? latestApproved

  const runs = useAsyncData(
    sessionId ? `runs:${sessionId}:${revision}` : null,
    (signal) => listExecutionRuns(sessionId!, signal),
  )
  // Runs of the selected suite only.
  const suiteVersionIds = new Set((versions.data ?? []).map((item) => item.version_id))
  const runList = (runs.data ?? []).filter((item) => suiteVersionIds.has(item.code_version_id)).sort((a, b) => b.started_at.localeCompare(a.started_at))
  const currentRunId = selectedRunId ?? runList[0]?.run_id ?? null

  const runDetail = useAsyncData(
    sessionId && currentRunId ? `run:${sessionId}:${currentRunId}` : null,
    (signal) => getExecutionRun(sessionId!, currentRunId!, signal),
  )
  const run = runDetail.data?.run_id === currentRunId ? runDetail.data : null

  // The tests of the plan this code version was built from.
  const tests = useAsyncData(
    sessionId && codeVersion ? `run-tests:${sessionId}:${codeVersion.version_id}` : null,
    async (signal) => {
      const code = await getArtifactVersion(
        sessionId!, 'playwright_code', codeVersion!.version_number, codeVersion!.suite_id, signal,
      )
      const plans = await listArtifactVersions(sessionId!, 'test_plan', codeVersion!.suite_id, signal)
      const plan = plans.find((item) => item.version_id === code.content.plan_version_id)
      const cases = plan && (await getArtifactVersion(
        sessionId!, 'test_plan', plan.version_number, plan.suite_id, signal,
      )).content.test_cases
      return {
        versionId: code.version_id,
        list: (Array.isArray(cases) ? cases : []).map((item: { test_id?: unknown; title?: unknown }) => ({
          id: String(item.test_id), title: String(item.title ?? ''),
        })),
      }
    },
  )
  const testList = tests.data && tests.data.versionId === codeVersion?.version_id ? tests.data.list : []
  // Stored as the unticked IDs, so every test is selected by default.
  const [skipped, setSkipped] = useStoredState(`${scope}:skipped:${codeVersion?.version_id}`, noIds)
  const chosen = testList.filter((test) => !skipped.includes(test.id)).map((test) => test.id)
  const isSubset = testList.length > 0 && chosen.length < testList.length

  async function handleRun() {
    if (!codeVersion) return
    setIsRunning(true)
    setActionError(null)
    setFeedback(null)
    try {
      const result = await runApprovedTests(sessionId!, codeVersion.version_id, isSubset ? chosen : undefined)
      setSelectedRunId(result.run_id)
      setRevision((value) => value + 1)
    } catch (error) {
      setActionError(errorMessage(error))
    } finally {
      setIsRunning(false)
    }
  }

  async function handleRevise() {
    if (!run || !feedback?.trim()) return
    setIsRevising(true)
    setActionError(null)
    try {
      await reviseCode(sessionId!, run.code_version_id, feedback.trim(), run.run_id)
      onNavigate('code')
    } catch (error) {
      setActionError(errorMessage(error))
      setIsRevising(false)
    }
  }

  if (!sessionId) {
    return (
      <section className="page-content" aria-labelledby="runs-title">
        <div className="page-heading"><h1 id="runs-title">Test runs</h1></div>
        <div className="panel phase2-panel">
          <EmptyState icon="play" title="No session yet" description="Inspect a page to start a session." />
        </div>
      </section>
    )
  }

  const runVersion = run && (versions.data ?? []).find((item) => item.version_id === run.code_version_id)
  const hasFailures = run ? run.failed_count > 0 || run.status !== 'passed' : false

  return (
    <section className="page-content" aria-labelledby="runs-title">
      <div className="page-heading">
        <h1 id="runs-title">Test runs</h1>
        <p>Run an approved code version in an isolated, visible browser and review each test’s evidence.</p>
      </div>

      {actionError && <div className="inline-alert is-error" role="alert">{actionError}</div>}

      <div className="panel phase2-panel run-trigger">
        {versions.isLoading && (versions.data ?? []).length === 0 ? (
          <div className="request-loading" role="status"><span className="loading-spinner" aria-hidden="true" />Loading approved versions…</div>
        ) : versions.error ? (
          <div className="inline-alert is-error" role="alert">{versions.error}</div>
        ) : !latestApproved ? (
          <>
            <EmptyState
              icon="shield"
              title="No approved code yet"
              description="Only a code version you approved in Code review can be run."
            />
            <div className="centered-actions">
              <button type="button" className="button button-primary" onClick={() => onNavigate('code')}>
                Open code review <Icon name="arrow-right" size={16} />
              </button>
            </div>
          </>
        ) : (
          <div className="run-trigger-row">
            <div className="version-picker">
              <label htmlFor="run-version">Approved version</label>
              <select
                id="run-version"
                value={codeVersion?.version_id ?? ''}
                disabled={isRunning}
                onChange={(event) => setSelectedVersionId(event.target.value)}
              >
                {[...approved].reverse().map((item) => (
                  <option key={item.version_id} value={item.version_id}>v{item.version_number}</option>
                ))}
              </select>
            </div>
            <button type="button" className="button button-primary" disabled={isRunning || !codeVersion || (testList.length > 0 && chosen.length === 0)} onClick={() => void handleRun()}>
              {isRunning ? <span className="loading-spinner" aria-hidden="true" /> : <Icon name="play" size={16} />}
              {isRunning ? 'Running tests…' : isSubset
                ? `Run ${chosen.length} Selected (Visible Browser)`
                : 'Run Approved Tests (Visible Browser)'}
            </button>
          </div>
        )}
        {latestApproved && testList.length > 1 && (
          <fieldset className="test-picker" disabled={isRunning}>
            <legend>Tests to run</legend>
            {testList.map((test) => (
              <label key={test.id}>
                <input
                  type="checkbox"
                  checked={!skipped.includes(test.id)}
                  onChange={() => setSkipped((ids) => ids.includes(test.id)
                    ? ids.filter((id) => id !== test.id) : [...ids, test.id])}
                />{' '}
                {test.id} — {test.title}
              </label>
            ))}
          </fieldset>
        )}
      </div>

      <div className="runs-grid">
        <section className="panel phase2-panel" aria-labelledby="run-history-title">
          <h2 id="run-history-title">Run history</h2>
          {runs.error ? (
            <div className="inline-alert is-error" role="alert">{runs.error}</div>
          ) : runList.length === 0 ? (
            <p className="muted-note">{runs.isLoading ? 'Loading runs…' : 'No runs yet.'}</p>
          ) : (
            <ul className="run-history">
              {runList.map((item) => {
                const status = runStatusLabels[item.status]
                const version = (versions.data ?? []).find((entry) => entry.version_id === item.code_version_id)
                return (
                  <li key={item.run_id}>
                    <button
                      type="button"
                      className={`run-history-item ${item.run_id === currentRunId ? 'is-active' : ''}`}
                      aria-current={item.run_id === currentRunId ? 'true' : undefined}
                      onClick={() => {
                        setSelectedRunId(item.run_id)
                        setFeedback(null)
                      }}
                    >
                      <StatusBadge tone={status.tone}>{status.label}</StatusBadge>
                      <span>
                        <strong>{item.passed_count}/{item.total_count} passed</strong>
                        <span className="muted-note">
                          {version ? `v${version.version_number} · ` : ''}
                          {formatInspectionTime(item.started_at)}
                        </span>
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </section>

        <section className="panel phase2-panel" aria-labelledby="run-detail-title">
          <h2 id="run-detail-title">Run results</h2>
          {runDetail.isLoading && !run ? (
            <div className="request-loading" role="status"><span className="loading-spinner" aria-hidden="true" />Loading run…</div>
          ) : runDetail.error ? (
            <div className="inline-alert is-error" role="alert">{runDetail.error}</div>
          ) : !run ? (
            <p className="muted-note">Run an approved version to see results here.</p>
          ) : (
            <>
              <div className="run-summary">
                <StatusBadge tone={runStatusLabels[run.status].tone}>{runStatusLabels[run.status].label}</StatusBadge>
                <dl className="stat-list">
                  <div><dt>Tests</dt><dd>{run.passed_count} passed · {run.failed_count} failed · {run.total_count} total</dd></div>
                  <div><dt>Code version</dt><dd>{runVersion ? `v${runVersion.version_number}` : run.code_version_id}</dd></div>
                  <div><dt>Target</dt><dd><a href={run.target_url} target="_blank" rel="noreferrer">{run.target_url}</a></dd></div>
                  <div className="timing-browser">
                    <dt>Browser execution time</dt>
                    <dd>{formatDuration(run.execution_duration_ms)}</dd>
                  </div>
                </dl>
                <p className="muted-note">
                  Browser time only. Model response time is reported separately under History &amp; telemetry.
                </p>
              </div>

              {run.blocked_origins.length > 0 && (
                <details className="blocked-origins">
                  <summary>{run.blocked_origins.length} outside request(s) blocked by the sandbox</summary>
                  <ul>{run.blocked_origins.map((origin) => <li key={origin}><code>{origin}</code></li>)}</ul>
                </details>
              )}

              <div className="run-cases">
                {run.cases.map((test) => (
                  <CaseCard key={test.test_id} test={test} onZoom={() => setZoomed(test)} />
                ))}
              </div>

              {(run.stdout || run.stderr) && (
                <details className="run-output">
                  <summary>Runner output</summary>
                  {run.stdout && <pre>{run.stdout}</pre>}
                  {run.stderr && <pre className="is-error">{run.stderr}</pre>}
                </details>
              )}

              <div className="revise-box">
                {feedback === null ? (
                  <button
                    type="button"
                    className={`button ${hasFailures ? 'button-primary' : 'button-secondary'}`}
                    onClick={() => setFeedback(hasFailures ? failureFeedback(run) : '')}
                  >
                    <Icon name="sparkles" size={16} /> Send Feedback &amp; Revise Test
                  </button>
                ) : (
                  <>
                    <label className="field-label" htmlFor="run-feedback">
                      Feedback for the AI (the run’s failures are attached)
                    </label>
                    <textarea
                      id="run-feedback"
                      className="feedback-input"
                      maxLength={4000}
                      value={feedback}
                      disabled={isRevising}
                      onChange={(event) => setFeedback(event.target.value)}
                    />
                    <div className="code-actions">
                      <button type="button" className="button button-secondary" disabled={isRevising} onClick={() => setFeedback(null)}>
                        Cancel
                      </button>
                      <button
                        type="button"
                        className="button button-primary"
                        disabled={isRevising || !feedback.trim()}
                        onClick={() => void handleRevise()}
                      >
                        {isRevising && <span className="loading-spinner" aria-hidden="true" />}
                        Revise and open code review
                      </button>
                    </div>
                    <p className="muted-note">The revision becomes a new version that must be approved before it can run.</p>
                  </>
                )}
              </div>

              {hasFailures ? (
                <NextStepCallout
                  variant="secondary"
                  title="Did the website change?"
                  description="If tests fail because elements moved or were renamed, rescan the site in Maintenance to find and repair the changed locators."
                  actionLabel="Go to maintenance"
                  onAction={() => onNavigate('maintain')}
                />
              ) : (
                <NextStepCallout
                  title="All tests passed"
                  description="Next, when the website changes, rescan it in Maintenance to check whether these tests still match the page."
                  actionLabel="Go to maintenance"
                  onAction={() => onNavigate('maintain')}
                />
              )}
            </>
          )}
        </section>
      </div>

      {zoomed && <ScreenshotZoom test={zoomed} onClose={() => setZoomed(null)} />}
    </section>
  )
}
