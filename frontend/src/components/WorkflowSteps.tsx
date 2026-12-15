const workflowSteps = ['Inspect', 'Design', 'Review code', 'Run', 'Maintain']

interface WorkflowStepsProps {
  /** Index of the current step, or -1 when the current page is not a workflow step. */
  currentStep: number
  /** When given, each step becomes a button that opens its page. */
  onSelectStep?: (step: number) => void
}

export function WorkflowSteps({ currentStep, onSelectStep }: WorkflowStepsProps) {
  return (
    <nav className="workflow" aria-label="Testing workflow">
      <ol>
        {workflowSteps.map((step, index) => {
          const isCurrentStep = index === currentStep
          const content = (
            <>
              <span className="step-number">{index + 1}</span>
              <span className="step-name">{step}</span>
            </>
          )

          return (
            <li
              key={step}
              className={isCurrentStep ? 'current-step' : ''}
              aria-current={isCurrentStep ? 'step' : undefined}
            >
              {onSelectStep ? (
                <button type="button" className="workflow-step-button" onClick={() => onSelectStep(index)}>
                  {content}
                </button>
              ) : content}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
