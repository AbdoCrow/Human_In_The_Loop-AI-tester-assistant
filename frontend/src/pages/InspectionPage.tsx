import { EmptyState } from '../components/EmptyState'
import { ElementSelection } from '../components/ElementSelection'
import { Icon } from '../components/Icon'
import { InspectedElementsList } from '../components/InspectedElementsList'
import { UrlInput } from '../components/UrlInput'
import type { Inspection, InspectionRequestStatus } from '../types'
import { formatInspectionTime } from '../utils/inspection'

interface InspectionPageProps {
  url: string
  inspection: Inspection | null
  selectedElementIds: string[]
  status: InspectionRequestStatus
  onUrlChange: (value: string) => void
  onInspect: (url: string) => Promise<void>
  onToggleElement: (elementId: string) => void
  onSetGoal: () => void
  canSetGoal: boolean
  disabled?: boolean
}

export default function InspectionPage({
  url,
  inspection,
  selectedElementIds,
  status,
  onUrlChange,
  onInspect,
  onToggleElement,
  onSetGoal,
  canSetGoal,
  disabled = false,
}: InspectionPageProps) {
  const isBusy = status !== 'idle'

  return (
    <section
      className="page-content inspection-page"
      aria-labelledby="inspection-title"
    >
      <div className="page-heading">
        <h1 id="inspection-title">Inspect your page</h1>
        <p>Choose a page, then select what you want to test.</p>
      </div>

      <UrlInput
        url={url}
        status={status}
        onUrlChange={onUrlChange}
        onInspect={onInspect}
        disabled={disabled}
      />

      <div className="inspection-grid">
        <section
          className="panel preview-panel"
          aria-labelledby="preview-title"
        >
          <div className="panel-heading">
            <h2 id="preview-title">Page preview</h2>
            <div className="panel-actions">
              <button
                className="button button-tint button-small"
                disabled
                title="Selecting on a page requires a browser preview"
              >
                <Icon name="cursor" size={18} />
                <span>Select on page</span>
              </button>
              <button
                className="button button-secondary button-small"
                disabled={!inspection || isBusy || disabled}
                title={!inspection ? 'Inspect a page first' : undefined}
                onClick={() => {
                  if (inspection) {
                    void onInspect(inspection.url)
                  }
                }}
              >
                <Icon name="refresh" size={18} />
                <span>Refresh</span>
              </button>
            </div>
          </div>

          <div className="browser-frame">
            <div className="browser-toolbar">
              <div className="browser-dots" aria-hidden="true">
                <i />
                <i />
                <i />
              </div>
              <div className="browser-address">
                <Icon name="globe" size={15} />
                <span className="browser-source" title={inspection?.url}>
                  {inspection?.url ?? 'No page loaded'}
                </span>
              </div>
            </div>
            <div className="browser-canvas">
              <EmptyState icon="browser" title="No preview available" />
            </div>
          </div>
        </section>

        <section
          className="panel elements-panel"
          aria-labelledby="elements-title"
        >
          <div className="panel-heading">
            <h2 id="elements-title">Observed elements</h2>
          </div>
          <InspectedElementsList
            key={inspection?.inspection_id ?? 'not-inspected'}
            inspection={inspection}
            selectedElementIds={selectedElementIds}
            isLoading={isBusy}
            onToggleElement={onToggleElement}
            disabled={disabled}
          />
          {inspection && !isBusy && (
            <div className="inspection-source">
              <a href={inspection.url} target="_blank" rel="noreferrer">
                <Icon name="link" size={15} />
                <span>{inspection.url}</span>
              </a>
              <time dateTime={inspection.inspected_at}>
                {formatInspectionTime(inspection.inspected_at)}
              </time>
            </div>
          )}
        </section>
      </div>

      <ElementSelection
        selectedElementIds={selectedElementIds}
        canSetGoal={canSetGoal}
        onSetGoal={onSetGoal}
      />
    </section>
  )
}
