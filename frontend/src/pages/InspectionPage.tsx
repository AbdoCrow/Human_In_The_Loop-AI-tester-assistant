import { useEffect } from 'react'
import { ElementSelection } from '../components/ElementSelection'
import { Icon } from '../components/Icon'
import { InspectedElementsList } from '../components/InspectedElementsList'
import { PagePreview } from '../components/PagePreview'
import { UrlInput } from '../components/UrlInput'
import type { Inspection, InspectionRequestStatus } from '../types'
import { formatInspectionTime } from '../utils/inspection'

interface InspectionPageProps {
  url: string
  inspection: Inspection | null
  selectedElementIds: string[]
  selectedElementId: string | null
  status: InspectionRequestStatus
  onUrlChange: (value: string) => void
  onInspect: (url: string) => Promise<void>
  canRefreshPreview: boolean
  isRefreshingPreview: boolean
  previewError: string | null
  onRefreshPreview: (scrollDeltaX?: number, scrollDeltaY?: number) => Promise<void>
  onSelectElement: (elementId: string | null) => void
  onToggleElement: (elementId: string) => void
  onSelectElements: (elementIds: string[]) => void
  onSetGoal: () => void
  canSetGoal: boolean
  disabled?: boolean
}

export default function InspectionPage({
  url,
  inspection,
  selectedElementIds,
  selectedElementId,
  status,
  onUrlChange,
  onInspect,
  canRefreshPreview,
  isRefreshingPreview,
  previewError,
  onRefreshPreview,
  onSelectElement,
  onToggleElement,
  onSelectElements,
  onSetGoal,
  canSetGoal,
  disabled = false,
}: InspectionPageProps) {
  const isBusy = status !== 'idle'
  const inspectionId = inspection?.inspection_id ?? null

  useEffect(() => {
    if (!inspectionId || !canRefreshPreview || isBusy || disabled) {
      return
    }

    let stopped = false
    let timer: ReturnType<typeof setTimeout>

    async function updatePreview() {
      if (document.visibilityState === 'visible') {
        await onRefreshPreview()
      }
      if (!stopped) {
        timer = setTimeout(updatePreview, 8_000)
      }
    }

    timer = setTimeout(updatePreview, 8_000)
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [inspectionId, canRefreshPreview, isBusy, disabled, onRefreshPreview])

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
                className="button button-secondary button-small"
                disabled={!canRefreshPreview || isBusy || isRefreshingPreview || disabled}
                aria-busy={isRefreshingPreview}
                title={canRefreshPreview ? 'Reinspect the current Chromium view' : 'Inspect the page to open its browser view'}
                onClick={() => void onRefreshPreview()}
              >
                {isRefreshingPreview
                  ? <span className="loading-spinner" aria-hidden="true" />
                  : <Icon name="refresh" size={18} />}
                <span>Refresh</span>
              </button>
            </div>
          </div>

          {previewError && <p className="preview-error" role="alert">{previewError}</p>}

          <PagePreview
            key={inspection?.inspection_id ?? 'not-inspected'}
            inspection={inspection}
            selectedElementIds={selectedElementIds}
            isLoading={isBusy}
            canRefreshPreview={canRefreshPreview}
            isRefreshingPreview={isRefreshingPreview}
            onScrollPreview={onRefreshPreview}
            disabled={disabled}
            onToggleElement={onToggleElement}
          />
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
            selectedElementId={selectedElementId}
            isLoading={isBusy}
            onSelectElement={onSelectElement}
            onToggleElement={onToggleElement}
            onSelectElements={onSelectElements}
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
