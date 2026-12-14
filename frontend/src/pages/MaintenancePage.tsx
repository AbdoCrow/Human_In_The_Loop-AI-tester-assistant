/**
 * Phase 2 Assisted Maintenance Page.
 *
 * Owner: Member 4 (Frontend User Interface, Diff/Telemetry & End-to-End Testing Lead)
 *
 * - "Rescan Target Website" action, with an optional modified URL (e.g. the v2 demo site).
 * - Locator Diff Table (`unchanged`, `locator_changed_clear`, `ambiguous`, `removed`)
 *   with a similarity signal breakdown.
 * - Ambiguity Resolver with clickable candidate cards when a change is ambiguous.
 * - Inline repair diff + an explicit "Approve & Apply Repair" gate, separate from
 *   approving the repaired version for a rerun.
 */

import { useMemo } from 'react'
import {
  clarifyMaintenanceReport,
  decideMaintenanceRepair,
  listArtifactVersions,
  rescanForMaintenance,
} from '../api/phase2Client'
import { DiffViewer } from '../components/DiffViewer'
import { EmptyState } from '../components/EmptyState'
import { Icon } from '../components/Icon'
import { StatusBadge } from '../components/StatusBadge'
import { ValidationChecklist } from '../components/ValidationChecklist'
import { useAsyncData } from '../hooks/useAsyncData'
import { useStoredState } from '../hooks/useStoredState'
import type { CandidateEvidence, LocatorDiffItem, MaintenanceReportResponse } from '../phase2Types'
import { parseUnifiedDiff } from '../utils/diff'
import {
  errorMessage,
  locatorChangeLabels,
  maintenanceStatusLabels,
  scorePercent,
} from '../utils/phase2Format'
import type { NavigateTo } from './navigation'

interface MaintenancePageProps {
  sessionId: string | null
  suiteId: string | null
  onNavigate: NavigateTo
}

interface Selection {
  candidateId: string | null
  guidance: string
}

const noSelections: Record<string, Selection> = {}

function SignalBreakdown({ candidate }: { candidate: CandidateEvidence }) {
  const signals = Object.entries(candidate.signal_scores)
  return (
    <div className="signal-breakdown">
      {signals.length > 0 && (
        <ul className="signal-bars" aria-label="Similarity signals">
          {signals.map(([name, score]) => (
            <li key={name}>
              <span className="signal-name">{name.replace(/_/g, ' ')}</span>
              <span className="signal-track" aria-hidden="true">
                <span className="signal-fill" style={{ width: scorePercent(score) }} />
              </span>
              <span className="signal-value">{scorePercent(score)}</span>
            </li>
          ))}
        </ul>
      )}
      {candidate.evidence_notes.length > 0 && (
        <ul className="evidence-notes">
          {candidate.evidence_notes.map((note, index) => <li key={index}>{note}</li>)}
        </ul>
      )}
    </div>
  )
}

function DiffRow({ item }: { item: LocatorDiffItem }) {
  const status = locatorChangeLabels[item.status]
  const candidate = item.recommended_candidate
  return (
    <tr>
      <td><code>{item.pom_property_name}</code><div className="cell-note">{item.old_label}</div></td>
      <td><code>{item.old_locator}</code></td>
      <td><StatusBadge tone={status.tone}>{status.label}</StatusBadge></td>
      <td>
        {candidate?.python_locator ? <code>{candidate.python_locator}</code> : '—'}
        {item.explanation && <div className="cell-note">{item.explanation}</div>}
        {candidate && (
          <details className="signal-details">
            <summary>Score {scorePercent(candidate.total_score)} · why?</summary>
            <SignalBreakdown candidate={candidate} />
          </details>
        )}
      </td>
      <td>{item.affected_test_ids.join(', ') || '—'}</td>
    </tr>
  )
}

export default function MaintenancePage({ sessionId, suiteId, onNavigate }: MaintenancePageProps) {
  const scope = `maintain:${sessionId}:${suiteId}`
  const [selectedVersionId, setSelectedVersionId] = useStoredState<string | null>(`${scope}:version`, null)
  const [url, setUrl] = useStoredState(`${scope}:url`, '')
  const [report, setReport] = useStoredState<MaintenanceReportResponse | null>(`${scope}:report`, null)
  const [selections, setSelections] = useStoredState(`${scope}:selections`, noSelections)
  const [isBusy, setIsBusy] = useStoredState(`${scope}:busy`, false)
  const [busyLabel, setBusyLabel] = useStoredState(`${scope}:busy-label`, '')
  const [actionError, setActionError] = useStoredState<string | null>(`${scope}:error`, null)

  const versions = useAsyncData(
    sessionId ? `maintain-versions:${sessionId}:${report?.applied_code_version_id ?? ''}` : null,
    (signal) => listArtifactVersions(sessionId!, 'playwright_code', suiteId, signal),
  )
  const approved = (versions.data ?? []).filter((item) => item.approval_status === 'approved')
  const latestApproved = approved[approved.length - 1] ?? null
  const codeVersion = approved.find((item) => item.version_id === selectedVersionId) ?? latestApproved

  const ambiguous = useMemo(
    () => report?.diff_items.filter((item) => item.status === 'ambiguous' || item.status === 'removed') ?? [],
    [report],
  )
  const proposedDiff = useMemo(
    () => (report?.proposed_unified_diff ? parseUnifiedDiff(report.proposed_unified_diff) : []),
    [report],
  )

  async function perform(label: string, action: () => Promise<MaintenanceReportResponse>) {
    setIsBusy(true)
    setBusyLabel(label)
    setActionError(null)
    try {
      const next = await action()
      setReport(next)
      setSelections({})
    } catch (error) {
      setActionError(errorMessage(error))
    } finally {
      setIsBusy(false)
    }
  }

  const handleRescan = () => perform('Rescanning the website…', () =>
    rescanForMaintenance(sessionId!, codeVersion!.version_id, url.trim() || undefined))

  const handleClarify = () => perform('Building the repair…', () =>
    clarifyMaintenanceReport(
      sessionId!,
      report!.report_id,
      ambiguous.map((item) => ({
        baseline_element_id: item.baseline_element_id,
        selected_rescan_element_id: selections[item.baseline_element_id]?.candidateId ?? null,
        guidance: selections[item.baseline_element_id]?.guidance || null,
      })),
    ))

  const handleDecision = (decision: 'approve_repair' | 'reject_repair') =>
    perform(decision === 'approve_repair' ? 'Applying the repair…' : 'Rejecting the repair…', () =>
      decideMaintenanceRepair(sessionId!, report!.report_id, decision))

  function updateSelection(elementId: string, changes: Partial<Selection>) {
    setSelections((current) => ({
      ...current,
      [elementId]: { ...(current[elementId] ?? { candidateId: null, guidance: '' }), ...changes },
    }))
  }

  if (!sessionId) {
    return (
      <section className="page-content" aria-labelledby="maintain-title">
        <div className="page-heading"><h1 id="maintain-title">Assisted maintenance</h1></div>
        <div className="panel phase2-panel">
          <EmptyState icon="refresh" title="No session yet" description="Inspect a page to start a session." />
        </div>
      </section>
    )
  }

  const allResolved = ambiguous.every((item) => {
    const choice = selections[item.baseline_element_id]
    return Boolean(choice?.candidateId || choice?.guidance.trim())
  })
  const statusInfo = report ? maintenanceStatusLabels[report.status] : null

  return (
    <section className="page-content" aria-labelledby="maintain-title">
      <div className="page-heading">
        <h1 id="maintain-title">Assisted maintenance</h1>
        <p>Rescan the website, see which locators changed, and approve an evidence-backed repair.</p>
      </div>

      {actionError && <div className="inline-alert is-error" role="alert">{actionError}</div>}

      <div className="panel phase2-panel">
        {versions.isLoading && (versions.data ?? []).length === 0 ? (
          <div className="request-loading" role="status"><span className="loading-spinner" aria-hidden="true" />Loading approved versions…</div>
        ) : versions.error ? (
          <div className="inline-alert is-error" role="alert">{versions.error}</div>
        ) : !latestApproved ? (
          <>
            <EmptyState
              icon="shield"
              title="No approved code yet"
              description="Maintenance compares an approved code version with a fresh scan of the website."
            />
            <div className="centered-actions">
              <button type="button" className="button button-primary" onClick={() => onNavigate('code')}>
                Open code review <Icon name="arrow-right" size={16} />
              </button>
            </div>
          </>
        ) : (
          <form
            className="rescan-form"
            onSubmit={(event) => {
              event.preventDefault()
              void handleRescan()
            }}
          >
            <div className="version-picker">
              <label htmlFor="maintain-version">Approved version</label>
              <select
                id="maintain-version"
                value={codeVersion?.version_id ?? ''}
                disabled={isBusy}
                onChange={(event) => setSelectedVersionId(event.target.value)}
              >
                {[...approved].reverse().map((item) => (
                  <option key={item.version_id} value={item.version_id}>v{item.version_number}</option>
                ))}
              </select>
            </div>
            <div className="rescan-url">
              <label htmlFor="rescan-url">Website URL (optional)</label>
              <input
                id="rescan-url"
                type="url"
                placeholder="Leave empty to rescan the original page, e.g. http://127.0.0.1:8080/v2/"
                value={url}
                disabled={isBusy}
                onChange={(event) => setUrl(event.target.value)}
              />
            </div>
            <button type="submit" className="button button-primary" disabled={isBusy || !codeVersion}>
              {isBusy && busyLabel.startsWith('Rescanning')
                ? <span className="loading-spinner" aria-hidden="true" />
                : <Icon name="refresh" size={16} />}
              Rescan Target Website
            </button>
          </form>
        )}
      </div>

      {isBusy && <div className="inline-alert" role="status"><span className="loading-spinner" aria-hidden="true" />{busyLabel}</div>}

      {report && statusInfo && (
        <>
          <section className="panel phase2-panel" aria-labelledby="locator-diff-title">
            <div className="panel-heading">
              <h2 id="locator-diff-title">Locator changes</h2>
              <StatusBadge tone={statusInfo.tone}>{statusInfo.label}</StatusBadge>
            </div>
            {report.status === 'clean' && (
              <p className="muted-note">Every locator still matches the same element. No repair is needed.</p>
            )}
            <div className="data-table-wrap">
              <table className="data-table">
                <thead>
                  <tr><th>Property</th><th>Old locator</th><th>Status</th><th>New locator &amp; evidence</th><th>Affected tests</th></tr>
                </thead>
                <tbody>
                  {report.diff_items.map((item) => <DiffRow key={item.baseline_element_id} item={item} />)}
                </tbody>
              </table>
            </div>
          </section>

          {report.status === 'clarification_required' && (
            <section className="panel phase2-panel" aria-labelledby="resolver-title">
              <h2 id="resolver-title">Resolve ambiguous changes</h2>
              {report.clarification_question && <p className="resolver-question">{report.clarification_question}</p>}
              {ambiguous.map((item) => {
                const choice = selections[item.baseline_element_id]
                return (
                  <fieldset key={item.baseline_element_id} className="resolver-item" disabled={isBusy}>
                    <legend>
                      <code>{item.pom_property_name}</code> was “{item.old_label}”
                      {item.score_margin !== null && <span className="muted-note"> · score margin {scorePercent(item.score_margin)}</span>}
                    </legend>
                    <div className="candidate-cards">
                      {item.candidates.map((candidate) => {
                        const isChosen = choice?.candidateId === candidate.rescan_element_id
                        return (
                          <label key={candidate.rescan_element_id} className={`candidate-card ${isChosen ? 'is-chosen' : ''}`}>
                            <input
                              type="radio"
                              name={`candidate-${item.baseline_element_id}`}
                              checked={isChosen}
                              onChange={() => updateSelection(item.baseline_element_id, { candidateId: candidate.rescan_element_id })}
                            />
                            <span className="candidate-heading">
                              <strong>{candidate.label}</strong>
                              <span className="candidate-score">{scorePercent(candidate.total_score)}</span>
                            </span>
                            {candidate.role && <span className="muted-note">{candidate.role}</span>}
                            {candidate.python_locator && <code>{candidate.python_locator}</code>}
                            <SignalBreakdown candidate={candidate} />
                          </label>
                        )
                      })}
                    </div>
                    <label className="field-label" htmlFor={`guidance-${item.baseline_element_id}`}>
                      Or describe the right element
                    </label>
                    <input
                      id={`guidance-${item.baseline_element_id}`}
                      className="text-input"
                      maxLength={1000}
                      placeholder="For example: the button that submits the login form"
                      value={choice?.guidance ?? ''}
                      onChange={(event) => updateSelection(item.baseline_element_id, { guidance: event.target.value })}
                    />
                  </fieldset>
                )
              })}
              <button type="button" className="button button-primary" disabled={isBusy || !allResolved} onClick={() => void handleClarify()}>
                Use these choices
              </button>
            </section>
          )}

          {report.status === 'proposal_ready' && (
            <section className="panel phase2-panel" aria-labelledby="repair-title">
              <h2 id="repair-title">Proposed repair</h2>
              {report.proposed_code?.change_summary && <p className="change-summary">{report.proposed_code.change_summary}</p>}
              {proposedDiff.length > 0 && (
                <DiffViewer lines={proposedDiff} fromLabel="current version" toLabel="repair" allowSideBySide={false} />
              )}
              <h3 className="subheading">Validation of the repaired code</h3>
              <ValidationChecklist report={report.proposed_validation} />
              <div className="approval-gate">
                <p className="muted-note">
                  Applying the repair saves it as a new <strong>pending</strong> code version. You still approve
                  that version separately before it can run.
                </p>
                <div className="code-actions">
                  <button
                    type="button"
                    className="button button-primary"
                    disabled={isBusy || report.proposed_validation?.passed === false}
                    onClick={() => void handleDecision('approve_repair')}
                  >
                    <Icon name="shield" size={16} /> Approve &amp; Apply Repair
                  </button>
                  <button type="button" className="button button-secondary" disabled={isBusy} onClick={() => void handleDecision('reject_repair')}>
                    Reject repair
                  </button>
                </div>
              </div>
            </section>
          )}

          {report.status === 'applied' && (
            <div className="inline-alert is-success" role="status">
              The repair is saved as a new code version. Approve it in code review before rerunning the tests.
              <button type="button" className="button button-primary button-small" onClick={() => onNavigate('code')}>
                Review repaired version <Icon name="arrow-right" size={15} />
              </button>
            </div>
          )}
          {report.status === 'rejected' && (
            <div className="inline-alert" role="status">The repair was rejected. Your current code version is unchanged.</div>
          )}
        </>
      )}
    </section>
  )
}
