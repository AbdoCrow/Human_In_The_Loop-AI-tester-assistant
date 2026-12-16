/**
 * Phase 2 Code Review Page.
 *
 * Owner: Member 4 (Frontend User Interface, Diff/Telemetry & End-to-End Testing Lead)
 *
 * - Tabs for `Page Object (.py)`, `Test Spec (.py)`, and `Diff vs. Previous Version`.
 * - The 4-layer Validation Checklist (syntax, security AST, POM structure,
 *   per-locator `match_count == 1` grounding table) and Assertion Integrity warnings.
 * - Manual code editing (creates a new `pending_review` version) and AI feedback revision.
 * - The version-bound "Approve This Version for Execution" gate (disabled if validation failed).
 */

import { useState } from 'react'
import {
  approveCodeVersion,
  diffArtifactVersions,
  editCodeVersion,
  generateCode,
  getArtifactVersion,
  listArtifactVersions,
  reviseCode,
} from '../api/phase2Client'
import { DiffViewer } from '../components/DiffViewer'
import { EmptyState } from '../components/EmptyState'
import { Icon } from '../components/Icon'
import { StatusBadge } from '../components/StatusBadge'
import { ValidationChecklist } from '../components/ValidationChecklist'
import { useAsyncData } from '../hooks/useAsyncData'
import { useStoredState } from '../hooks/useStoredState'
import type { ArtifactVersionDetail, CodeArtifactPayload } from '../phase2Types'
import { formatInspectionTime } from '../utils/inspection'
import { approvalLabels, errorMessage, sourceActionLabels } from '../utils/phase2Format'
import { readCodeArtifact } from '../validation/phase2Responses'
import type { NavigateTo } from './navigation'

interface CodeReviewPageProps {
  sessionId: string | null
  suiteId: string | null
  onNavigate: NavigateTo
}

interface EditDraft {
  versionNumber: number
  pom: string
  spec: string
}

type Tab = 'pom' | 'spec' | 'diff'

function readCode(version: ArtifactVersionDetail): CodeArtifactPayload | null {
  try {
    return readCodeArtifact(version.content)
  } catch {
    return null
  }
}

export default function CodeReviewPage({ sessionId, suiteId, onNavigate }: CodeReviewPageProps) {
  const scope = `code:${sessionId}:${suiteId}`
  // Bumped after every change so lists and details reload.
  const [revision, setRevision] = useStoredState(`${scope}:revision`, 0)
  const [editDraft, setEditDraft] = useStoredState<EditDraft | null>(`${scope}:draft`, null)
  const [selectedNumber, setSelectedNumber] = useState<number | null>(editDraft?.versionNumber ?? null)
  const [tab, setTab] = useState<Tab>('pom')
  const [isBusy, setIsBusy] = useStoredState(`${scope}:busy`, false)
  const [actionError, setActionError] = useStoredState<string | null>(`${scope}:error`, null)
  const [notice, setNotice] = useStoredState<string | null>(`${scope}:notice`, null)
  const [feedback, setFeedback] = useStoredState(`${scope}:feedback`, '')

  const versions = useAsyncData(
    sessionId ? `code-versions:${sessionId}:${revision}` : null,
    (signal) => listArtifactVersions(sessionId!, 'playwright_code', suiteId, signal),
  )
  const versionList = versions.data ?? []
  const latest = versionList[versionList.length - 1] ?? null
  const currentNumber = selectedNumber ?? latest?.version_number ?? null

  const detail = useAsyncData(
    sessionId && currentNumber ? `code-version:${sessionId}:${currentNumber}:${revision}` : null,
    (signal) => getArtifactVersion(sessionId!, 'playwright_code', currentNumber!, suiteId, signal),
  )
  const version = detail.data?.version_number === currentNumber ? detail.data : null
  const code = version ? readCode(version) : null

  const diff = useAsyncData(
    sessionId && tab === 'diff' && currentNumber && currentNumber > 1
      ? `code-diff:${sessionId}:${currentNumber}:${revision}`
      : null,
    (signal) =>
      diffArtifactVersions(
        sessionId!, 'playwright_code', currentNumber! - 1, currentNumber!, suiteId, signal,
      ),
  )

  const plans = useAsyncData(
    sessionId ? `code-plans:${sessionId}:${revision}` : null,
    (signal) => listArtifactVersions(sessionId!, 'test_plan', suiteId, signal),
  )
  const approvedPlan = [...(plans.data ?? [])].reverse().find((plan) => plan.approval_status === 'approved')
  const builtFromPlan = (plans.data ?? []).find((plan) => plan.version_id === version?.content.plan_version_id)

  async function perform(action: () => Promise<string | void>) {
    setIsBusy(true)
    setActionError(null)
    setNotice(null)
    try {
      const message = await action()
      if (message) setNotice(message)
    } catch (error) {
      setActionError(errorMessage(error))
    } finally {
      setIsBusy(false)
    }
  }

  function showVersion(next: ArtifactVersionDetail) {
    setSelectedNumber(next.version_number)
    setEditDraft(null)
    setRevision((value) => value + 1)
  }

  const handleGenerate = () => {
    if (editDraft && !window.confirm('Generating new code discards your unsaved edit. Continue?')) return
    return generateFromPlan()
  }

  const generateFromPlan = () => perform(async () => {
    const planList = await listArtifactVersions(sessionId!, 'test_plan', suiteId)
    const approvedPlan = [...planList].reverse().find((plan) => plan.approval_status === 'approved')
    if (!approvedPlan) {
      throw new Error('Approve test cases first: code is generated from an approved test plan.')
    }
    const created = await generateCode(sessionId!, approvedPlan.version_id)
    showVersion(created)
    return `Generated v${created.version_number} from test plan v${approvedPlan.version_number}.`
  })

  const handleRevise = () => perform(async () => {
    if (!version) return
    const revised = await reviseCode(sessionId!, version.version_id, feedback.trim())
    setFeedback('')
    showVersion(revised)
    return `Saved the AI revision as v${revised.version_number}. Review and approve it before running.`
  })

  const handleSaveEdit = () => perform(async () => {
    if (!version || !editDraft || !code) return
    const edited = await editCodeVersion(sessionId!, version.version_number, {
      page_object_code: editDraft.pom,
      test_spec_code: editDraft.spec,
      element_bindings: code.element_bindings,
    }, version.suite_id)
    showVersion(edited)
    return `Saved your edit as v${edited.version_number}. It needs a new approval.`
  })

  const handleDecision = (decision: 'approve' | 'reject') => perform(async () => {
    if (!version) return
    const decided = await approveCodeVersion(sessionId!, version.version_number, decision, version.suite_id)
    showVersion(decided)
    return decision === 'approve'
      ? `v${decided.version_number} is approved for execution.`
      : `v${decided.version_number} was rejected.`
  })

  if (!sessionId) {
    return (
      <section className="page-content" aria-labelledby="code-title">
        <div className="page-heading"><h1 id="code-title">Code review</h1></div>
        <div className="panel phase2-panel">
          <EmptyState icon="code" title="No session yet" description="Inspect a page to start a session." />
        </div>
      </section>
    )
  }

  const validationPassed = version?.validation?.passed ?? false
  const isApproved = version?.approval_status === 'approved'
  const isLatest = version?.version_number === latest?.version_number

  return (
    <section className="page-content" aria-labelledby="code-title">
      <div className="page-heading">
        <h1 id="code-title">Code review</h1>
        <p>Review the generated Playwright page object and tests, then approve one exact version to run.</p>
      </div>

      {actionError && (
        <div className="inline-alert is-error" role="alert">
          {actionError}
          <button type="button" className="button button-secondary button-small" onClick={() => onNavigate('goal')}>
            <Icon name="arrow-left" size={15} /> Edit test cases
          </button>
        </div>
      )}
      {notice && (
        <div className="inline-alert is-success" role="status">
          {notice}
          {isApproved && (
            <button type="button" className="button button-primary button-small" onClick={() => onNavigate('runs')}>
              Go to test runs <Icon name="arrow-right" size={15} />
            </button>
          )}
        </div>
      )}

      {versions.isLoading && (versions.data ?? []).length === 0 ? (
        <div className="panel phase2-panel">
          <div className="request-loading" role="status"><span className="loading-spinner" aria-hidden="true" />Loading code versions…</div>
        </div>
      ) : versions.error ? (
        <div className="panel phase2-panel">
          <div className="inline-alert is-error" role="alert">{versions.error}</div>
          <div className="centered-actions">
            <button type="button" className="button button-secondary" onClick={versions.reload}>Retry</button>
            <button type="button" className="button button-primary" disabled={isBusy} onClick={() => void handleGenerate()}>
              <Icon name="sparkles" size={17} /> Generate code
            </button>
          </div>
        </div>
      ) : versionList.length === 0 ? (
        <div className="panel phase2-panel">
          <EmptyState
            icon="code"
            title="No code yet"
            description="Generate a Playwright page object and tests from your approved test plan."
          />
          <div className="centered-actions">
            <button type="button" className="button button-primary" disabled={isBusy} onClick={() => void handleGenerate()}>
              {isBusy ? <span className="loading-spinner" aria-hidden="true" /> : <Icon name="sparkles" size={17} />}
              {isBusy ? 'Generating code…' : 'Generate code'}
            </button>
            <button type="button" className="button button-secondary" disabled={isBusy} onClick={() => onNavigate('goal')}>
              <Icon name="arrow-left" size={17} /> Edit test cases
            </button>
          </div>
        </div>
      ) : (
        <div className="code-review-grid">
          <div className="panel phase2-panel code-panel">
            <div className="panel-heading">
              <div className="version-picker">
                <label htmlFor="code-version">Version</label>
                <select
                  id="code-version"
                  value={currentNumber ?? ''}
                  disabled={isBusy}
                  onChange={(event) => {
                    setSelectedNumber(Number(event.target.value))
                    setEditDraft(null)
                  }}
                >
                  {[...versionList].reverse().map((item) => (
                    <option key={item.version_id} value={item.version_number}>
                      v{item.version_number} · {sourceActionLabels[item.source_action]} · {approvalLabels[item.approval_status].label}
                    </option>
                  ))}
                </select>
              </div>
              {version && (
                <div className="version-meta">
                  <StatusBadge tone={approvalLabels[version.approval_status].tone}>
                    {approvalLabels[version.approval_status].label}
                  </StatusBadge>
                  <span>{sourceActionLabels[version.source_action]}</span>
                  <time dateTime={version.created_at}>{formatInspectionTime(version.created_at)}</time>
                </div>
              )}
            </div>

            {code?.change_summary && <p className="change-summary">{code.change_summary}</p>}

            <div className="tabs" role="tablist" aria-label="Code files">
              <button type="button" role="tab" aria-selected={tab === 'pom'} onClick={() => setTab('pom')}>
                Page Object (.py)
              </button>
              <button type="button" role="tab" aria-selected={tab === 'spec'} onClick={() => setTab('spec')}>
                Test Spec (.py)
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'diff'}
                disabled={!currentNumber || currentNumber < 2}
                title={currentNumber && currentNumber < 2 ? 'v1 has no previous version' : undefined}
                onClick={() => setTab('diff')}
              >
                Diff vs. previous version
              </button>
            </div>

            <div className="tab-panel" role="tabpanel">
              {detail.isLoading && !version ? (
                <div className="request-loading" role="status"><span className="loading-spinner" aria-hidden="true" />Loading v{currentNumber}…</div>
              ) : detail.error ? (
                <div className="inline-alert is-error" role="alert">
                  {detail.error}
                  <button type="button" className="button button-secondary button-small" onClick={detail.reload}>Retry</button>
                </div>
              ) : !version ? null : tab === 'diff' ? (
                diff.isLoading ? (
                  <div className="request-loading" role="status"><span className="loading-spinner" aria-hidden="true" />Comparing versions…</div>
                ) : diff.error ? (
                  <div className="inline-alert is-error" role="alert">{diff.error}</div>
                ) : diff.data ? (
                  <DiffViewer lines={diff.data.lines} fromLabel={`v${diff.data.from_version}`} toLabel={`v${diff.data.to_version}`} />
                ) : null
              ) : editDraft ? (
                <label className="code-editor">
                  <span className="sr-only">{tab === 'pom' ? 'Page object code' : 'Test spec code'}</span>
                  <textarea
                    spellCheck={false}
                    value={tab === 'pom' ? editDraft.pom : editDraft.spec}
                    onChange={(event) => setEditDraft((draft) => draft && (
                      tab === 'pom' ? { ...draft, pom: event.target.value } : { ...draft, spec: event.target.value }
                    ))}
                  />
                </label>
              ) : code ? (
                <>
                  <p className="file-name"><code>{tab === 'pom' ? code.page_object_filename : code.test_spec_filename}</code></p>
                  <pre className="code-block"><code>{tab === 'pom' ? code.page_object_code : code.test_spec_code}</code></pre>
                </>
              ) : (
                <pre className="code-block"><code>{version.canonical_text}</code></pre>
              )}
            </div>

            {version && code && tab !== 'diff' && (
              <div className="code-actions">
                {editDraft ? (
                  <>
                    <button type="button" className="button button-secondary" disabled={isBusy} onClick={() => setEditDraft(null)}>
                      Cancel edit
                    </button>
                    <button type="button" className="button button-primary" disabled={isBusy} onClick={() => void handleSaveEdit()}>
                      <Icon name="save" size={16} /> Save as new version
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    className="button button-secondary"
                    disabled={isBusy}
                    onClick={() => {
                      setSelectedNumber(version.version_number)
                      setEditDraft({
                        versionNumber: version.version_number,
                        pom: code.page_object_code,
                        spec: code.test_spec_code,
                      })
                    }}
                  >
                    Edit code
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="code-side">
            <section className="panel phase2-panel" aria-labelledby="regenerate-title">
              <h2 id="regenerate-title">Generate from the test plan</h2>
              <p className="muted-note">
                {approvedPlan
                  ? <>Latest approved plan: <strong>v{approvedPlan.version_number}</strong>.</>
                  : 'No approved test plan yet.'}
                {builtFromPlan && ` The code you are viewing was built from plan v${builtFromPlan.version_number}.`}
                {' '}To fix the test cases themselves, reopen them in Design and approve them again.
              </p>
              <div className="code-actions">
                {approvedPlan && (
                  <button
                    type="button"
                    className="button button-secondary"
                    disabled={isBusy}
                    onClick={() => void handleGenerate()}
                  >
                    <Icon name="sparkles" size={16} /> Generate from plan v{approvedPlan.version_number}
                  </button>
                )}
                <button type="button" className="button button-secondary" onClick={() => onNavigate('goal')}>
                  <Icon name="arrow-left" size={16} /> Edit test cases
                </button>
              </div>
            </section>

            <section className="panel phase2-panel" aria-labelledby="validation-title">
              <h2 id="validation-title">Validation checklist</h2>
              {version && <ValidationChecklist report={version.validation} />}
            </section>

            <section className="panel phase2-panel approval-gate" aria-labelledby="approval-title">
              <h2 id="approval-title">Approve for execution</h2>
              <p className="muted-note">
                Approval applies only to <strong>v{currentNumber}</strong>. Any later edit, revision, repair
                or restore creates a new version that needs its own approval.
              </p>
              {!isLatest && version && (
                <p className="muted-note">You are viewing an older version. The latest is v{latest?.version_number}.</p>
              )}
              <div className="code-actions">
                <button
                  type="button"
                  className="button button-primary"
                  disabled={isBusy || !version || !validationPassed || isApproved || Boolean(editDraft)}
                  onClick={() => void handleDecision('approve')}
                >
                  <Icon name="shield" size={16} />
                  {isApproved ? `v${currentNumber} is approved` : 'Approve This Version for Execution'}
                </button>
                <button
                  type="button"
                  className="button button-secondary"
                  disabled={isBusy || !version || version.approval_status === 'rejected' || Boolean(editDraft)}
                  onClick={() => void handleDecision('reject')}
                >
                  Reject
                </button>
              </div>
              {version && !validationPassed && (
                <p className="field-error">Fix the validation errors before this version can be approved.</p>
              )}
              {isApproved && (
                <button type="button" className="text-button" onClick={() => onNavigate('runs')}>Run the approved tests →</button>
              )}
            </section>

            <section className="panel phase2-panel" aria-labelledby="revise-title">
              <h2 id="revise-title">Ask the AI to revise</h2>
              <label className="field-label" htmlFor="revise-feedback">What should change?</label>
              <textarea
                id="revise-feedback"
                className="feedback-input"
                maxLength={4000}
                placeholder="For example: TC-002 should expect the text “Invalid email or password.”"
                value={feedback}
                disabled={isBusy || !version}
                onChange={(event) => setFeedback(event.target.value)}
              />
              <button
                type="button"
                className="button button-secondary"
                disabled={isBusy || !version || !feedback.trim()}
                onClick={() => void handleRevise()}
              >
                <Icon name="sparkles" size={16} /> Revise as a new version
              </button>
            </section>
          </div>
        </div>
      )}
    </section>
  )
}
