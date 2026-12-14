import type { ReactNode } from 'react'
import { listTestSuites } from '../api/phase2Client'
import { useAsyncData } from '../hooks/useAsyncData'
import { useStoredState } from '../hooks/useStoredState'

interface Props {
  sessionId: string | null
  /** The page and goal being worked on, used to pick the matching suite. */
  url: string | null
  goal: string
  /** Changing this reloads the suite list. */
  refreshKey: string
  children: (suiteId: string | null) => ReactNode
}

/** Same page + goal rule as the backend's `suite_key`. */
function suiteKey(url: string | null, goal: string | null): string {
  let page = url?.trim() ?? ''
  try {
    const parsed = new URL(page)
    page = `${parsed.protocol}//${parsed.host}${parsed.pathname.replace(/\/+$/, '')}${parsed.search}`
  } catch {
    // Not a full URL: compare the text as it is.
  }
  return `${page}\n${(goal ?? '').trim().replace(/\s+/g, ' ').toLowerCase()}`
}

/** Lets the tester choose which test suite (one goal on one page) a page shows. */
export function SuiteScope({ sessionId, url, goal, refreshKey, children }: Props) {
  const currentKey = suiteKey(url, goal)
  const [chosenId, setChosenId] = useStoredState<string | null>(`suite:${sessionId}:${currentKey}`, null)
  const suites = useAsyncData(
    sessionId ? `suites:${sessionId}:${refreshKey}` : null,
    (signal) => listTestSuites(sessionId!, signal),
  )

  if (sessionId && !suites.data && !suites.error) {
    return (
      <div className="page-content">
        <div className="request-loading" role="status">
          <span className="loading-spinner" aria-hidden="true" />Loading test suites…
        </div>
      </div>
    )
  }

  const list = sessionId ? suites.data ?? [] : []
  const selected = list.find((suite) => suite.suite_id === chosenId) ??
    list.find((suite) => suiteKey(suite.url, suite.testing_goal) === currentKey) ??
    list[list.length - 1]

  return (
    <>
      {list.length > 1 && (
        <div className="version-picker suite-picker">
          <label htmlFor="suite-picker">Test suite</label>
          <select id="suite-picker" value={selected?.suite_id ?? ''} onChange={(event) => setChosenId(event.target.value)}>
            {list.map((suite) => (
              <option key={suite.suite_id} value={suite.suite_id}>
                {suite.name}{suite.url ? ` — ${suite.url}` : ''}
              </option>
            ))}
          </select>
        </div>
      )}
      {children(selected?.suite_id ?? null)}
    </>
  )
}
