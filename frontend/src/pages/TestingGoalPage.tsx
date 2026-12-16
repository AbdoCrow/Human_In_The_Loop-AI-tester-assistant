import type { FormEvent } from 'react'
import { AssistantResponse } from '../components/AssistantResponse'
import { EmptyState } from '../components/EmptyState'
import { Icon } from '../components/Icon'
import { NextStepCallout } from '../components/NextStepCallout'
import { SavedTestPlans } from '../components/SavedTestPlans'
import { TestingGoalInput } from '../components/TestingGoalInput'
import { TestCaseReview } from '../components/TestCaseReview'
import type { AssistantMessage, AssistantWorkflow, Inspection, ReviewAction, TestCase } from '../types'
import { getElementId, getElementLabel } from '../utils/inspection'

interface TestingGoalPageProps {
  sessionId: string | null
  inspection: Inspection
  selectedElementIds: string[]
  goal: string
  draftMessage: string
  messages: AssistantMessage[]
  workflow: AssistantWorkflow | null
  error: string | null
  isBusy: boolean
  isSending: boolean
  isSubmittingGoal: boolean
  hasSession: boolean
  onGoalChange: (value: string) => void
  onDraftChange: (value: string) => void
  onAnalyze: () => Promise<void>
  onSend: () => Promise<void>
  onReviewAction: (action: ReviewAction, cases?: TestCase[]) => Promise<void>
  onLoadPlan: (planVersionId: string) => Promise<void>
  onToggleElement: (elementId: string) => void
  onBack: () => void
  /** Opens Code review once test cases are approved. */
  onContinue: () => void
}

export default function TestingGoalPage({
  sessionId,
  inspection,
  selectedElementIds,
  goal,
  draftMessage,
  messages,
  workflow,
  error,
  isBusy,
  isSending,
  isSubmittingGoal,
  hasSession,
  onGoalChange,
  onDraftChange,
  onAnalyze,
  onSend,
  onReviewAction,
  onLoadPlan,
  onToggleElement,
  onBack,
  onContinue,
}: TestingGoalPageProps) {
  const selectedElements = inspection.elements.flatMap((element) => {
    const id = getElementId(element)

    if (!id || !selectedElementIds.includes(id)) {
      return []
    }

    return [{ id, label: getElementLabel(element) }]
  })
  const hasRequestContext = hasSession && selectedElements.length > 0 && !isBusy
  const canAnalyze = hasRequestContext && goal.trim().length > 0
  const needsClarification = workflow?.stage === 'clarification'
  const casesApproved = workflow?.stage === 'cases_approved' && workflow.approved_ids.length > 0
  const canSend =
    hasRequestContext && needsClarification && draftMessage.trim().length > 0

  function handleReply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    if (canSend) {
      void onSend()
    }
  }

  return (
    <section className="page-content" aria-labelledby="goal-title">
      <div className="page-heading">
        <h1 id="goal-title">What would you like to test?</h1>
      </div>

      <div className="goal-grid">
        <div className="goal-column">
          <TestingGoalInput
            goal={goal}
            canAnalyze={canAnalyze}
            isBusy={isBusy}
            isSubmitting={isSubmittingGoal}
            onChange={onGoalChange}
            onAnalyze={onAnalyze}
          />

          <section
            className="panel goal-selection-panel"
            aria-labelledby="selected-title"
          >
            <div className="panel-heading">
              <h2 id="selected-title">Selected elements</h2>
              <button className="text-button" onClick={onBack}>
                Change selection
              </button>
            </div>
            {selectedElements.length === 0 ? (
              <EmptyState icon="elements" title="No elements selected" />
            ) : (
              <ul className="goal-selected-elements">
                {selectedElements.map(({ id, label }) => (
                  <li key={id}>
                    <label className="element-choice">
                      <input
                        type="checkbox"
                        checked
                        disabled={isBusy}
                        onChange={() => onToggleElement(id)}
                      />
                      <span className="element-label">{label}</span>
                    </label>
                    <span className="element-id">{id}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>

        <section className="panel assistant-panel" aria-labelledby="assistant-title">
          <div className="assistant-heading">
            <span className="assistant-mark">
              <Icon name="assistant" size={25} />
            </span>
            <h2 id="assistant-title">Assistant</h2>
          </div>

          <AssistantResponse messages={messages} isSending={isSending} error={error} />

          {needsClarification && <form className="assistant-reply-form" onSubmit={handleReply}>
            <label className="sr-only" htmlFor="assistant-reply">
              Reply to assistant
            </label>
            <textarea
              id="assistant-reply"
              value={draftMessage}
              onChange={(event) => onDraftChange(event.target.value)}
              placeholder="Reply to the assistant"
              rows={2}
              maxLength={2000}
              disabled={isBusy}
              required
            />
            <button
              className="button button-primary"
              type="submit"
              disabled={!canSend}
              aria-busy={isSending && !isSubmittingGoal}
            >
              {isSending && !isSubmittingGoal && (
                <span className="loading-spinner" aria-hidden="true" />
              )}
              Send
            </button>
          </form>}
        </section>
      </div>

      {!!workflow?.cases.length && (
        <TestCaseReview key={workflow.revision} workflow={workflow}
          onAction={onReviewAction} onRegenerate={onAnalyze} disabled={!canAnalyze} />
      )}

      {hasSession && sessionId && (
        <SavedTestPlans
          sessionId={sessionId}
          refreshKey={workflow?.revision ?? 0}
          disabled={isBusy}
          onLoad={onLoadPlan}
        />
      )}

      {casesApproved && (
        <NextStepCallout
          title={`${workflow.approved_ids.length} test case${workflow.approved_ids.length === 1 ? '' : 's'} approved`}
          description="Next, generate the Playwright page object and tests from them, then review the code."
          actionLabel="Go to code review"
          onAction={onContinue}
        />
      )}

      <footer className="goal-footer">
        <button className="button button-secondary" onClick={onBack}>
          <Icon name="arrow-left" size={20} />
          Back to inspection
        </button>
        <div className="goal-footer-actions">
          <button
            className="button button-secondary"
            disabled
            title="Separate goal saving is unavailable"
          >
            <Icon name="save" size={19} />
            Save goal
          </button>
          <button
            className="button button-primary"
            disabled={!casesApproved}
            title={casesApproved ? undefined : 'Approve test cases first'}
            onClick={onContinue}
          >
            Continue to code review
            <Icon name="arrow-right" size={19} />
          </button>
        </div>
      </footer>
    </section>
  )
}
