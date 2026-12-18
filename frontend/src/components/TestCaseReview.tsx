import { useState } from 'react'
import type { AssistantWorkflow, EvidenceSummary, ReviewAction, TestCase } from '../types'

interface Props {
  workflow: AssistantWorkflow
  disabled: boolean
  onAction: (action: ReviewAction, cases?: TestCase[]) => Promise<void>
  onRegenerate: () => Promise<void>
}

function caseMarkdown(test: TestCase, status: string): string {
  const cell = (text: string) => text.replace(/\|/g, '\\|').replace(/\r?\n/g, ' ')
  const bullets = (items: string[]) => items.length ? items.map((item) => '- ' + item).join('\n') : '- None specified.'
  return [
    '## ' + test.test_id + ' — ' + test.title,
    '',
    '**Test ID:** ' + test.test_id,
    '**Type:** ' + test.type,
    '**Priority:** ' + test.priority,
    '**Objective:** ' + test.objective,
    '**Element IDs:** ' + test.element_ids.join(', '),
    '',
    '**Preconditions:**', '', bullets(test.preconditions),
    '', '**Test Data:**', '', bullets(test.test_data.map((value) =>
      '`' + JSON.stringify(value).replace(/`/g, '\\u0060') + '`',
    )),
    '', '**Test Steps:**', '',
    '| Step | Action | Expected Result |',
    '| --- | --- | --- |',
    ...test.steps.map((step, index) => '| ' + (index + 1) + ' | ' + cell(step.action) + ' | ' + cell(step.expected_result) + ' |'),
    '', '**Final Expected Result:** ' + test.final_expected_result,
    '', '**Status:** ' + status,
  ].join('\n')
}

function CaseDetails({ test, status }: { test: TestCase; status: string }) {
  return (
    <>
      <h3>{test.test_id} — {test.title}</h3>
      <p><strong>Test ID:</strong> {test.test_id}</p>
      <p><strong>Type:</strong> {test.type} · <strong>Priority:</strong> {test.priority}</p>
      <p><strong>Objective:</strong> {test.objective}</p>
      <p><strong>Element IDs:</strong> {test.element_ids.join(', ')}</p>
      <strong>Preconditions</strong>
      {test.preconditions.some(Boolean)
        ? <ul>{test.preconditions.filter(Boolean).map((item, index) => <li key={index}>{item}</li>)}</ul>
        : <p>None specified.</p>}
      <strong>Test data</strong>
      {test.test_data.length > 0
        ? <ul>{test.test_data.map((item, index) => <li key={index}><code>{JSON.stringify(item)}</code></li>)}</ul>
        : <p>None specified.</p>}
      <strong>Test steps</strong>
      <div className="test-case-table">
        <table>
          <thead><tr><th>Step</th><th>Action</th><th>Expected result</th></tr></thead>
          <tbody>
            {test.steps.map((step, index) => (
              <tr key={index}><td>{index + 1}</td><td>{step.action}</td><td>{step.expected_result}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      <p><strong>Final expected result:</strong> {test.final_expected_result}</p>
      <p><strong>Status:</strong> {status}</p>
    </>
  )
}

function CaseEditor({ test, disabled, onChange }: {
  test: TestCase
  disabled: boolean
  onChange: (changes: Partial<TestCase>) => void
}) {
  return (
    <details className="test-case-edit">
      <summary>Edit {test.test_id}</summary>
      <fieldset disabled={disabled}>
        <label>Title<input value={test.title} maxLength={160} onChange={(e) => onChange({ title: e.target.value })} /></label>
        <label>Type<select value={test.type} onChange={(e) => onChange({ type: e.target.value as TestCase['type'] })}>
          <option>Positive</option><option>Negative</option><option>Boundary</option>
        </select></label>
        <label>Priority<select value={test.priority} onChange={(e) => onChange({ priority: e.target.value as TestCase['priority'] })}>
          <option>High</option><option>Medium</option><option>Low</option>
        </select></label>
        <label>Objective<textarea value={test.objective} maxLength={500} onChange={(e) => onChange({ objective: e.target.value })} /></label>
        <label>Element IDs<input value={test.element_ids.join(',')} onChange={(e) => onChange({ element_ids: e.target.value.split(',') })} /></label>
        <label>Preconditions (one per line)<textarea value={test.preconditions.join('\n')} onChange={(e) => onChange({ preconditions: e.target.value.split('\n') })} /></label>
        <label>Test data (one per line)<textarea value={test.test_data.join('\n')} onChange={(e) => onChange({ test_data: e.target.value.split('\n') })} /></label>
        {test.steps.map((step, index) => (
          <div className="test-case-edit-step" key={index}>
            <label>Step {index + 1} action<input value={step.action} maxLength={500} onChange={(e) => {
              onChange({ steps: test.steps.map((item, i) => i === index ? { ...item, action: e.target.value } : item) })
            }} /></label>
            <label>Step {index + 1} expected result<input value={step.expected_result} maxLength={500} onChange={(e) => {
              onChange({ steps: test.steps.map((item, i) => i === index ? { ...item, expected_result: e.target.value } : item) })
            }} /></label>
            <button type="button" className="text-button" disabled={test.steps.length === 1}
              onClick={() => onChange({ steps: test.steps.filter((_, i) => i !== index) })}>Remove step {index + 1}</button>
          </div>
        ))}
        <button type="button" className="text-button" disabled={test.steps.length >= 12}
          onClick={() => onChange({ steps: [...test.steps, { action: '', expected_result: '' }] })}>Add step</button>
        <label>Final expected result<textarea value={test.final_expected_result} maxLength={500}
          onChange={(e) => onChange({ final_expected_result: e.target.value })} /></label>
      </fieldset>
    </details>
  )
}

const evidenceGroups: Array<{ key: keyof EvidenceSummary; label: string; tone: string; hint: string }> = [
  { key: 'observed_facts', label: 'Observed facts', tone: 'success', hint: 'Seen on the inspected page.' },
  { key: 'confirmed_business_rules', label: 'Confirmed rules', tone: 'info', hint: 'Stated by you.' },
  { key: 'explicit_assumptions', label: 'Assumptions', tone: 'warning', hint: 'Not confirmed: check these.' },
]

/** Separates what the AI saw, what you confirmed, and what it assumed. */
function EvidencePanel({ evidence }: { evidence: EvidenceSummary }) {
  const groups = evidenceGroups.filter((group) => evidence[group.key].length > 0)
  if (groups.length === 0) return null
  return (
    <section className="evidence-panel" aria-label="Evidence behind these test cases">
      {groups.map((group) => (
        <div key={group.key} className="evidence-group">
          <span className={`status-badge tone-${group.tone}`}>
            {group.label} · {evidence[group.key].length}
          </span>
          <span className="muted-note">{group.hint}</span>
          <ul>{evidence[group.key].map((item, index) => <li key={index}>{item}</li>)}</ul>
        </div>
      ))}
    </section>
  )
}

export function TestCaseReview({ workflow, disabled, onAction, onRegenerate }: Props) {
  const [drafts, setDrafts] = useState(workflow.cases)
  const inReview = workflow.stage === 'case_review'
  // Reopened cases start from the last decision instead of all pending.
  const [rejected, setRejected] = useState<string[]>(() =>
    inReview && workflow.approved_ids.length > 0
      ? workflow.cases.map((test) => test.test_id).filter((id) => !workflow.approved_ids.includes(id))
      : [],
  )
  const approved = drafts.filter((item) => !rejected.includes(item.test_id))

  function statusFor(id: string) {
    if (inReview) {
      return rejected.includes(id) ? 'Rejected' : 'Pending Review'
    }
    return workflow.approved_ids.includes(id) ? 'Approved' : 'Rejected'
  }

  function exportMarkdown() {
    const contents = drafts.map((test) => caseMarkdown(test, statusFor(test.test_id))).join('\n\n')
    const file = new Blob([contents], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(file)
    const link = document.createElement('a')
    link.href = url
    link.download = 'test-cases.md'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  return (
    <section className="panel test-case-review" aria-label="Test case review">
      <div className="panel-heading">
        <h2>Test cases</h2>
        <button type="button" className="button button-secondary button-small" onClick={exportMarkdown}>Export Markdown</button>
      </div>
      {workflow.evidence_summary && <EvidencePanel evidence={workflow.evidence_summary} />}
      {drafts.map((test) => (
        <article key={test.test_id}
          className={`test-case${statusFor(test.test_id) === 'Rejected' ? ' is-rejected' : ''}`}>
          <CaseDetails test={test} status={statusFor(test.test_id)} />
          {inReview && (
            <>
              <button type="button"
                className={`button button-small ${rejected.includes(test.test_id) ? 'button-secondary' : 'button-reject'}`}
                disabled={disabled}
                aria-pressed={rejected.includes(test.test_id)}
                onClick={() => setRejected((ids) => ids.includes(test.test_id)
                  ? ids.filter((id) => id !== test.test_id) : [...ids, test.test_id])}
              >
                {rejected.includes(test.test_id) ? 'Restore' : 'Reject'} {test.test_id}
              </button>
              <CaseEditor test={test} disabled={disabled} onChange={(changes) =>
                setDrafts((items) => items.map((item) => item.test_id === test.test_id ? { ...item, ...changes } : item))
              } />
            </>
          )}
        </article>
      ))}

      <div className="test-case-actions">
        <button type="button" className="button button-secondary" disabled={disabled} onClick={() => void onRegenerate()}>
          Regenerate test cases
        </button>
        {!inReview && (
          <button type="button" className="button button-secondary" disabled={disabled}
            title="Edit these test cases again and re-approve them without regenerating"
            onClick={() => void onAction('reopen_cases')}>
            Reopen for editing
          </button>
        )}
        {inReview && (
          <button type="button" className="button button-primary" disabled={disabled} onClick={() => void onAction(
            'approve_cases',
            approved.map((test) => ({
              ...test,
              element_ids: test.element_ids.map((id) => id.trim()).filter(Boolean),
              preconditions: test.preconditions.filter((item) => item.trim()),
            })),
          )}>
            {approved.length ? 'Approve selected test cases' : 'Confirm rejection'}
          </button>
        )}
      </div>
    </section>
  )
}
