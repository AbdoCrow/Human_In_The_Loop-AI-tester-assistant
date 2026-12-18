import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
} from 'react'
import { EmptyState } from './components/EmptyState'
import { AssistantResponse } from './components/AssistantResponse'
import { Icon, type IconName } from './components/Icon'
import { SuiteScope } from './components/SuiteScope'
import { WorkflowSteps } from './components/WorkflowSteps'
import { useInspectionWorkspace } from './hooks/useInspectionWorkspace'
import { useAssistant } from './hooks/useAssistant'
import CodeReviewPage from './pages/CodeReviewPage'
import HistoryPage from './pages/HistoryPage'
import InspectionPage from './pages/InspectionPage'
import MaintenancePage from './pages/MaintenancePage'
import TestRunsPage from './pages/TestRunsPage'
import TestingGoalPage from './pages/TestingGoalPage'
import type { Page } from './pages/navigation'
import { formatInspectionTime } from './utils/inspection'

/** Which workflow step (Inspect, Design, Review code, Run, Maintain) each page belongs to. */
const workflowStepPages: Page[] = ['inspect', 'goal', 'code', 'runs', 'maintain']

interface NavigationItem {
  label: string
  icon: IconName
  page?: Page
}

const mobileMediaQuery = '(max-width: 699px)'

const navigationItems: NavigationItem[] = [
  { label: 'Overview', icon: 'home', page: 'overview' },
  { label: 'Inspect page', icon: 'search', page: 'inspect' },
  { label: 'Test cases', icon: 'checkbox', page: 'goal' },
  { label: 'Code review', icon: 'code', page: 'code' },
  { label: 'Test runs', icon: 'play', page: 'runs' },
  { label: 'Maintenance', icon: 'refresh', page: 'maintain' },
  { label: 'History', icon: 'history', page: 'history' },
]

function App() {
  const {
    sessionId,
    inspections,
    savedSession,
    activeInspection,
    selectedElementIds,
    selectedElementId,
    url,
    status,
    error,
    isBusy: isWorkspaceBusy,
    canRefreshPreview,
    isRefreshingPreview,
    previewError,
    needsSessionReload,
    setUrl,
    inspectUrl,
    refreshPreview,
    selectInspection,
    selectElement,
    selectElements,
    toggleElement,
    loadSavedSession,
  } = useInspectionWorkspace()
  const assistant = useAssistant({
    sessionId,
    inspection: activeInspection,
    selectedElementIds,
    savedSession,
    isWorkspaceBusy,
    canSaveScopeAutomatically: canRefreshPreview,
  })
  const isBusy = isWorkspaceBusy || assistant.isSending
  const hasSession = sessionId !== null && !needsSessionReload
  const canSetGoal = hasSession && Boolean(activeInspection) &&
    selectedElementIds.length > 0 && !isBusy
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
  } else if (assistant.isSending) {
    sessionLabel = 'Waiting for assistant…'
  } else if (assistant.scopeStatus === 'saving') {
    sessionLabel = 'Saving scope…'
  } else if (assistant.scopeStatus === 'error') {
    sessionLabel = 'Scope not saved'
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
          <WorkflowSteps
            currentStep={workflowStepPages.indexOf(currentPage)}
            onSelectStep={(step) => navigateToPage(workflowStepPages[step])}
          />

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

          {(currentPage === 'inspect' || (currentPage === 'goal' && !activeInspection)) && (
            <InspectionPage
              url={url}
              inspection={activeInspection}
              selectedElementIds={selectedElementIds}
              selectedElementId={selectedElementId}
              status={status}
              onUrlChange={setUrl}
              onInspect={inspectUrl}
              canRefreshPreview={canRefreshPreview}
              isRefreshingPreview={isRefreshingPreview}
              previewError={previewError}
              onRefreshPreview={refreshPreview}
              onSelectElement={selectElement}
              onToggleElement={toggleElement}
              onSelectElements={selectElements}
              onSetGoal={() => navigateToPage('goal')}
              canSetGoal={canSetGoal}
              disabled={assistant.isSending}
            />
          )}

          {currentPage === 'goal' && activeInspection && (
            <TestingGoalPage
              sessionId={sessionId}
              inspection={activeInspection}
              selectedElementIds={selectedElementIds}
              goal={assistant.goal}
              draftMessage={assistant.draftMessage}
              messages={assistant.messages}
              workflow={assistant.workflow}
              error={assistant.error}
              isBusy={isBusy}
              isSending={assistant.isSending}
              isSubmittingGoal={assistant.isSubmittingGoal}
              hasSession={hasSession}
              onGoalChange={assistant.setGoal}
              onDraftChange={assistant.setDraftMessage}
              onAnalyze={assistant.analyzeSelection}
              onSend={assistant.sendMessage}
              onReviewAction={assistant.workflowAction}
              onLoadPlan={async (planVersionId) => {
                // Follow the switch to the plan's page, elements and goal.
                if (await assistant.loadPlan(planVersionId)) {
                  await loadSavedSession()
                }
              }}
              onToggleElement={toggleElement}
              onBack={() => navigateToPage('inspect')}
              onContinue={() => navigateToPage('code')}
            />
          )}

          {(currentPage === 'code' || currentPage === 'runs' || currentPage === 'maintain') && (
            <SuiteScope
              key={sessionId}
              sessionId={hasSession ? sessionId : null}
              url={activeInspection?.url ?? null}
              goal={assistant.goal}
              refreshKey={currentPage}
            >
              {(suiteId) => {
                const props = {
                  sessionId: hasSession ? sessionId : null,
                  suiteId,
                  onNavigate: navigateToPage,
                }
                if (currentPage === 'code') return <CodeReviewPage key={suiteId} {...props} />
                if (currentPage === 'runs') return <TestRunsPage key={suiteId} {...props} />
                return <MaintenancePage key={suiteId} {...props} />
              }}
            </SuiteScope>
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
                <h1 id="history-title">History &amp; telemetry</h1>
              </div>
              <SuiteScope
                key={sessionId}
                sessionId={hasSession ? sessionId : null}
                url={activeInspection?.url ?? null}
                goal={assistant.goal}
                refreshKey={currentPage}
              >
                {(suiteId) => (
                  <HistoryPage
                    key={suiteId}
                    sessionId={hasSession ? sessionId : null}
                    suiteId={suiteId}
                    inspectionId={activeInspection?.inspection_id ?? null}
                  />
                )}
              </SuiteScope>
              <h2 className="section-title">Inspected pages</h2>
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
              {(savedSession?.testing_goal || assistant.allMessages.length > 0) && (
                <section
                  className="panel session-activity"
                  aria-labelledby="session-activity-title"
                >
                  <h2 id="session-activity-title">Session conversation</h2>
                  {savedSession?.testing_goal && (
                    <div className="saved-goal">
                      <h3>Saved goal</h3>
                      <p>{savedSession.testing_goal}</p>
                    </div>
                  )}
                  {assistant.allMessages.length > 0 && (
                    <AssistantResponse
                      messages={assistant.allMessages}
                      isSending={assistant.isSending}
                    />
                  )}
                </section>
              )}
            </section>
          )}
        </main>
      </div>
    </div>
  )
}
export default App
