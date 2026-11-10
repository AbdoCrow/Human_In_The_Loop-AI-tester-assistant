import { EmptyState } from '../components/EmptyState'
import { Icon } from '../components/Icon'
import { UrlInput } from '../components/UrlInput'

export default function InspectionPage() {
  return (
    <section
      className="page-content inspection-page"
      aria-labelledby="inspection-title"
    >
      <div className="page-heading">
        <h1 id="inspection-title">Inspect your page</h1>
        <p>Choose a page, then select what you want to test.</p>
      </div>

      <UrlInput />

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
                disabled
                title="Inspect a page before refreshing"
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
                <span>No page loaded</span>
                <Icon name="lock" size={13} />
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
          <div className="element-search">
            <Icon name="search" size={18} />
            <input
              type="search"
              aria-label="Search observed elements"
              placeholder="Search by label, role, or element type"
              disabled
            />
          </div>
          <div className="elements-empty">
            <EmptyState
              icon="elements"
              title="No elements yet"
              description="Inspect a page to view its elements."
            />
          </div>
        </section>
      </div>

      <div className="selection-bar">
        <div className="selection-summary">
          <span className="selection-icon">
            <Icon name="checkbox" size={24} />
          </span>
          <strong>No elements selected</strong>
        </div>
        <button className="button button-primary" disabled>
          Set testing goal
          <Icon name="arrow-right" size={20} />
        </button>
      </div>
    </section>
  )
}
