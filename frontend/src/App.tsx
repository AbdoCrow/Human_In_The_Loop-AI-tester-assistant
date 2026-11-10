import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
} from 'react'
import { EmptyState } from './components/EmptyState'
import { Icon, type IconName } from './components/Icon'
import { WorkflowSteps } from './components/WorkflowSteps'
import { useInspectionWorkspace } from './hooks/useInspectionWorkspace'
import InspectionPage from './pages/InspectionPage'
import { formatInspectionTime } from './utils/inspection'

type Page = 'overview' | 'inspect' | 'history'

interface NavigationItem {
  label: string
  icon: IconName
  page?: Page
}

const mobileMediaQuery = '(max-width: 699px)'

const navigationItems: NavigationItem[] = [
  { label: 'Overview', icon: 'home', page: 'overview' },
  { label: 'Inspect page', icon: 'search', page: 'inspect' },
  { label: 'Test cases', icon: 'checkbox' },
  { label: 'Code review', icon: 'code' },
  { label: 'Test runs', icon: 'play' },
  { label: 'History', icon: 'history', page: 'history' },
]

function App() {
  const {
    sessionId,
    inspections,
    activeInspection,
    selectedElementIds,
    url,
    status,
    error,
    isBusy,
    needsSessionReload,
    setUrl,
    inspectUrl,
    selectInspection,
    toggleElement,
    loadSavedSession,
  } = useInspectionWorkspace()
  const [currentPage, setCurrentPage] = useState<Page>('inspect')
  const [isMenuOpen, setIsMenuOpen] = useState(false)
  const [isMobile, setIsMobile] = useState(
    () => window.matchMedia(mobileMediaQuery).matches,
  )

  const menuButtonRef = useRef<HTMLButtonElement>(null)
  const closeButtonRef = useRef<HTMLButtonElement>(null)

  let sessionLabel = 'No session connected'

  if (status === 'loading-session') {
    sessionLabel = 'Loading session…'
  } else if (status === 'creating-session') {
    sessionLabel = 'Creating session…'
  } else if (sessionId) {
    sessionLabel = needsSessionReload ? 'Session unavailable' : 'Session connected'
  }

  useEffect(() => {
    const mediaQuery = window.matchMedia(mobileMediaQuery)

    function handleViewportChange() {
      setIsMobile(mediaQuery.matches)
      setIsMenuOpen(false)
    }

    mediaQuery.addEventListener('change', handleViewportChange)

    return () => {
      mediaQuery.removeEventListener('change', handleViewportChange)
    }
  }, [])

  useEffect(() => {
    if (isMenuOpen) {
      closeButtonRef.current?.focus()
    }
  }, [isMenuOpen])

  function closeMenu() {
    setIsMenuOpen(false)

    // Wait for the menu to close before focusing the now-active content.
    window.requestAnimationFrame(() => {
      menuButtonRef.current?.focus()
    })
  }

  function navigateToPage(nextPage: Page) {
    setCurrentPage(nextPage)
    setIsMenuOpen(false)

    window.requestAnimationFrame(() => {
      document.getElementById('main-content')?.focus()
    })
  }

  function handleAppKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'Escape' && isMenuOpen) {
      closeMenu()
    }
  }

  function handleBrandClick(event: MouseEvent<HTMLAnchorElement>) {
    event.preventDefault()
    navigateToPage('inspect')
  }

  return (
    <div className="app-shell" onKeyDown={handleAppKeyDown}>
      <a className="skip-link" href="#main-content">
        Skip to main content
      </a>

      {isMenuOpen && (
        <button
          className="sidebar-backdrop"
          aria-label="Close navigation"
          onClick={closeMenu}
        />
      )}

      <aside
        id="workspace-navigation"
        className={`sidebar ${isMenuOpen ? 'is-open' : ''}`}
        aria-label="Workspace"
        inert={isMobile && !isMenuOpen}
      >
        <button
          ref={closeButtonRef}
          className="icon-button mobile-close"
          aria-label="Close navigation"
          onClick={closeMenu}
        >
          ×
        </button>

        <a className="brand" href="#inspect" onClick={handleBrandClick}>
          <span className="brand-mark">
            <Icon name="code" size={26} />
          </span>
          <span>
            Web Testing<br />Assistant
          </span>
        </a>

        <nav className="navigation" aria-label="Main navigation">
          {navigationItems.map((item) => {
            const isActive = item.page === currentPage
            const isUnavailable = !item.page

            return (
              <button
                key={item.label}
                className={`nav-item ${isActive ? 'is-active' : ''}`}
                aria-current={isActive ? 'page' : undefined}
                disabled={isUnavailable}
                title={isUnavailable ? 'Unavailable' : undefined}
                onClick={() => {
                  if (item.page) {
                    navigateToPage(item.page)
                  }
                }}
              >
                <Icon name={item.icon} size={23} />
                <span>{item.label}</span>
                {isUnavailable && (
                  <Icon name="lock" size={13} className="nav-lock" />
                )}
              </button>
            )
          })}
        </nav>

        <div className="workspace-identity">
          <span className="workspace-avatar">
            <Icon name="layers" size={21} />
          </span>
          <div>
            <strong>Local workspace</strong>
            <span>{sessionLabel}</span>
          </div>
          <Icon name="shield" size={18} />
        </div>
      </aside>

      <div className="main-shell" inert={isMobile && isMenuOpen}>
        <header className="workspace-header">
          <button
            ref={menuButtonRef}
            className="icon-button mobile-menu"
            aria-label="Open navigation"
            aria-expanded={isMenuOpen}
            aria-controls="workspace-navigation"
            onClick={() => setIsMenuOpen(!isMenuOpen)}
          >
            <Icon name="menu" />
          </button>
          <span className="workspace-title">Testing workspace</span>
          <span className="header-divider" />
          <div className="target-label">
            <span>Target</span>
            {activeInspection ? (
              <a
                className="target-url"
                href={activeInspection.url}
                title={activeInspection.url}
                target="_blank"
                rel="noreferrer"
              >
                {activeInspection.url}
              </a>
            ) : (
              <span className="target-empty">No page inspected</span>
            )}
          </div>
        </header>

        <main id="main-content" tabIndex={-1}>
          <WorkflowSteps />

          {error && (
            <div className="request-error" role="alert">
              <Icon name="info" size={19} />
              <p>{error}</p>
              {sessionId && needsSessionReload && (
                <button
                  className="button button-secondary button-small"
                  disabled={isBusy}
                  onClick={() => void loadSavedSession()}
                >
                  Retry
                </button>
              )}
            </div>
          )}

          {currentPage === 'inspect' && (
            <InspectionPage
              url={url}
              inspection={activeInspection}
              selectedElementIds={selectedElementIds}
              status={status}
              onUrlChange={setUrl}
              onInspect={inspectUrl}
              onToggleElement={toggleElement}
            />
          )}

          {currentPage === 'overview' && (
            <section className="page-content" aria-labelledby="overview-title">
              <div className="page-heading">
                <h1 id="overview-title">Overview</h1>
              </div>
              <div className="panel overview-panel">
                {status === 'loading-session' ? (
                  <div className="request-loading" role="status">
                    <span className="loading-spinner" aria-hidden="true" />
                    Loading session…
                  </div>
                ) : activeInspection ? (
                  <div className="overview-inspection">
                    <Icon name="browser" size={30} />
                    <h2>{activeInspection.url}</h2>
                    <time dateTime={activeInspection.inspected_at}>
                      {formatInspectionTime(activeInspection.inspected_at)}
                    </time>
                  </div>
                ) : (
                  <EmptyState
                    icon="search"
                    title={needsSessionReload ? 'Inspections unavailable' : 'No inspections yet'}
                  />
                )}
                <button
                  className="button button-primary"
                  onClick={() => navigateToPage('inspect')}
                >
                  {activeInspection ? 'Open inspection' : 'Inspect a page'}
                  <Icon name="arrow-right" size={19} />
                </button>
              </div>
            </section>
          )}

          {currentPage === 'history' && (
            <section className="page-content" aria-labelledby="history-title">
              <div className="page-heading">
                <h1 id="history-title">Inspection history</h1>
              </div>
              <div className="panel history-panel" aria-busy={isBusy}>
                {status === 'loading-session' ? (
                  <div className="request-loading" role="status">
                    <span className="loading-spinner" aria-hidden="true" />
                    Loading history…
                  </div>
                ) : inspections.length > 0 ? (
                  <ul className="inspection-history">
                    {inspections.map((inspection) => (
                      <li key={inspection.inspection_id}>
                        <button
                          className="inspection-history-item"
                          disabled={isBusy}
                          onClick={() => {
                            selectInspection(inspection.inspection_id)
                            navigateToPage('inspect')
                          }}
                        >
                          <Icon name="browser" size={23} />
                          <span>
                            <strong>{inspection.url}</strong>
                            <time dateTime={inspection.inspected_at}>
                              {formatInspectionTime(inspection.inspected_at)}
                            </time>
                          </span>
                          <Icon name="arrow-right" size={19} />
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <EmptyState
                    icon="history"
                    title={needsSessionReload ? 'History unavailable' : 'No inspection history yet'}
                  />
                )}
              </div>
            </section>
          )}
        </main>
      </div>
    </div>
  )
}

export default App
