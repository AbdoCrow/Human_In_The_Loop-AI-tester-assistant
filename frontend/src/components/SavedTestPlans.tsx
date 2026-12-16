import { useState } from 'react'
import { listArtifactVersions, listTestSuites } from '../api/phase2Client'
import { useAsyncData } from '../hooks/useAsyncData'
import { formatInspectionTime } from '../utils/inspection'
import { sourceActionLabels } from '../utils/phase2Format'

interface Props {
  sessionId: string
  /** Changing this reloads the list (e.g. after a new approval). */
  refreshKey: string | number
  disabled: boolean
  onLoad: (planVersionId: string) => Promise<void>
}

/** Every saved test plan version of the session, so an older design can be edited again. */
export function SavedTestPlans({ sessionId, refreshKey, disabled, onLoad }: Props) {
  const [chosenId, setChosenId] = useState<string | null>(null)
  const plans = useAsyncData(`saved-plans:${sessionId}:${refreshKey}`, async (signal) => {
    const suites = await listTestSuites(sessionId, signal)
    const perSuite = await Promise.all(suites.map(async (suite) => {
      const versions = await listArtifactVersions(sessionId, 'test_plan', suite.suite_id, signal)
      return versions.map((version) => ({ version, suiteName: suite.name }))
    }))
    return perSuite.flat().sort((a, b) => b.version.created_at.localeCompare(a.version.created_at))
  })

  const list = plans.data ?? []
  if (!plans.error && list.length === 0) return null
  const selected = list.find((item) => item.version.version_id === chosenId) ?? list[0]

  return (
    <section className="panel saved-plans" aria-labelledby="saved-plans-title">
      <div className="panel-heading">
        <h2 id="saved-plans-title">Saved test plans</h2>
      </div>
      {plans.error ? (
        <div className="inline-alert is-error" role="alert">
          {plans.error}
          <button type="button" className="button button-secondary button-small" onClick={plans.reload}>Retry</button>
        </div>
      ) : (
        <>
          <p className="muted-note">
            Load an earlier design to edit its test cases and approve them again as a new version.
          </p>
          <div className="version-picker">
            <label htmlFor="saved-plan">Test plan</label>
            <select
              id="saved-plan"
              value={selected?.version.version_id ?? ''}
              disabled={disabled}
              onChange={(event) => setChosenId(event.target.value)}
            >
              {list.map(({ version, suiteName }) => (
                <option key={version.version_id} value={version.version_id}>
                  {suiteName} · v{version.version_number} · {sourceActionLabels[version.source_action]}
                  {' · '}{formatInspectionTime(version.created_at)}
                </option>
              ))}
            </select>
          </div>
          <button
            type="button"
            className="button button-secondary"
            disabled={disabled || !selected}
            onClick={() => selected && void onLoad(selected.version.version_id)}
          >
            Load for editing
          </button>
        </>
      )}
    </section>
  )
}
