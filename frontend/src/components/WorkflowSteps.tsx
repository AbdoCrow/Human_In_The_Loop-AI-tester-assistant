const workflowSteps = ['Inspect', 'Design', 'Review code', 'Run', 'Maintain']

export function WorkflowSteps({ currentStep }: { currentStep: number }) {
  return (
    <nav className="workflow" aria-label="Testing workflow">
      <ol>
        {workflowSteps.map((step, index) => {
          const isCurrentStep = index === currentStep

          return (
            <li
              key={step}
              className={isCurrentStep ? 'current-step' : ''}
              aria-current={isCurrentStep ? 'step' : undefined}
            >
              <span className="step-number">{index + 1}</span>
              <span className="step-name">{step}</span>
              {/* TODO(Member 4): Remove the "(unavailable)" marker for steps >= 2 as
                  Code Review, Test Runs, and Maintenance pages go live. */}
              {index >= 2 && (
                <span className="sr-only"> (unavailable)</span>
              )}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
