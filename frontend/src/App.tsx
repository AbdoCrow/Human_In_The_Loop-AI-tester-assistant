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
import InspectionPage from './pages/InspectionPage'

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
  const [currentPage, setCurrentPage] = useState<Page>('inspect')
  const [isMenuOpen, setIsMenuOpen] = useState(false)
  const [isMobile, setIsMobile] = useState(
    () => window.matchMedia(mobileMediaQuery).matches,
  )

  const menuButtonRef = useRef<HTMLButtonElement>(null)
  const closeButtonRef = useRef<HTMLButtonElement>(null)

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
            <span>No session connected</span>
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
            <span className="target-empty">No page inspected</span>
          </div>
        </header>

        <main id="main-content" tabIndex={-1}>
          <WorkflowSteps />

          {currentPage === 'inspect' && <InspectionPage />}

          {currentPage === 'overview' && (
            <section className="page-content" aria-labelledby="overview-title">
              <div className="page-heading">
                <h1 id="overview-title">Overview</h1>
              </div>
              <div className="panel overview-panel">
                <EmptyState icon="search" title="No inspections yet" />
                <button
                  className="button button-primary"
                  onClick={() => navigateToPage('inspect')}
                >
                  Inspect a page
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
              <div className="panel history-panel">
                <EmptyState icon="history" title="No inspection history yet" />
              </div>
            </section>
          )}
        </main>
      </div>
    </div>
  )
}

export default App
