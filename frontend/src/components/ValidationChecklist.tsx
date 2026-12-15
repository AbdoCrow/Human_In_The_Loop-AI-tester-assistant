import type { LocatorCheckResult, ValidationReport } from '../phase2Types'
import { StatusBadge } from './StatusBadge'
import type { Tone } from '../utils/phase2Format'

const locatorStatus: Record<LocatorCheckResult['status'], { label: string; tone: Tone }> = {
  verified_unique: { label: 'Unique (1 match)', tone: 'success' },
  live_checked: { label: 'Checked live', tone: 'success' },
  missing: { label: 'Not found', tone: 'danger' },
  non_unique: { label: 'Several matches', tone: 'danger' },
  unverified: { label: 'Not verified', tone: 'warning' },
}

function CheckRow({ ok, label, detail }: { ok: boolean; label: string; detail: string }) {
  return (
    <li className={`check-row ${ok ? 'is-ok' : 'is-failed'}`}>
      <span className="check-mark" aria-hidden="true">{ok ? '✓' : '✕'}</span>
      <span>
        <strong>{label}</strong>
        <span className="check-detail">{detail}</span>
      </span>
      <span className="sr-only">{ok ? 'passed' : 'failed'}</span>
    </li>
  )
}

/**
 * The 4-layer validation checklist (syntax, security, POM structure, locator
 * grounding) plus Assertion Integrity warnings and the per-locator table.
 */
export function ValidationChecklist({ report }: { report: ValidationReport | null }) {
  if (!report) {
    return <p className="muted-note">This version has no validation report.</p>
  }

  const assertionWarnings = report.warnings.filter((item) => /assertion/i.test(item))
  const otherWarnings = report.warnings.filter((item) => !/assertion/i.test(item))

  return (
    <div className="validation-checklist">
      <div className="validation-summary">
        <StatusBadge tone={report.passed ? 'success' : 'danger'}>
          {report.passed ? 'Validation passed' : 'Validation failed'}
        </StatusBadge>
      </div>

      <ol className="check-list">
        <CheckRow ok={report.syntax_ok} label="1. Syntax" detail="Both files parse as valid Python." />
        <CheckRow
          ok={report.security_ok}
          label="2. Security (AST)"
          detail="No file, network, process or dynamic-code calls."
        />
        <CheckRow
          ok={report.pom_structure_ok}
          label="3. Page Object structure"
          detail="Locators live in the page object; tests use its properties."
        />
        <CheckRow
          ok={report.locators_verified}
          label="4. Locator grounding"
          detail="Every locator matches exactly one observed element (match_count == 1)."
        />
      </ol>

      {(!report.assertions_intact || assertionWarnings.length > 0) && (
        <div className="assertion-warning" role="note">
          <strong>Assertion Integrity</strong>
          {assertionWarnings.length > 0
            ? <ul>{assertionWarnings.map((item, index) => <li key={index}>{item}</li>)}</ul>
            : <p>Some assertions were weakened or removed compared with the previous version.</p>}
        </div>
      )}

      {report.errors.length > 0 && (
        <div className="validation-messages is-error">
          <strong>Errors</strong>
          <ul>{report.errors.map((item, index) => <li key={index}>{item}</li>)}</ul>
        </div>
      )}
      {otherWarnings.length > 0 && (
        <div className="validation-messages is-warning">
          <strong>Warnings</strong>
          <ul>{otherWarnings.map((item, index) => <li key={index}>{item}</li>)}</ul>
        </div>
      )}

      {report.locator_checks.length > 0 && (
        <div className="data-table-wrap">
          <table className="data-table">
            <caption>Locator grounding</caption>
            <thead>
              <tr><th>Property</th><th>Element</th><th>Locator</th><th>Matches</th><th>Status</th></tr>
            </thead>
            <tbody>
              {report.locator_checks.map((check) => (
                <tr key={check.property_name}>
                  <td><code>{check.property_name}</code></td>
                  <td>{check.element_id ?? '—'}</td>
                  <td><code>{check.locator_expression}</code>{check.detail && <div className="cell-note">{check.detail}</div>}</td>
                  <td>{check.match_count ?? '—'}</td>
                  <td>
                    <StatusBadge tone={locatorStatus[check.status].tone}>
                      {locatorStatus[check.status].label}
                    </StatusBadge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
