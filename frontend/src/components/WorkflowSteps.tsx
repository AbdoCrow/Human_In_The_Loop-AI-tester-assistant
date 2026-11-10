const workflowSteps = ['Inspect', 'Design', 'Review code', 'Run', 'Maintain']

export function WorkflowSteps() {
  return (
    <nav className="workflow" aria-label="Testing workflow">
      <ol>
        {workflowSteps.map((step, index) => {
          const isCurrentStep = index === 0

          return (
            <li
              key={step}
              className={isCurrentStep ? 'current-step' : ''}
              aria-current={isCurrentStep ? 'step' : undefined}
            >
              <span className="step-number">{index + 1}</span>
              <span className="step-name">{step}</span>
              {!isCurrentStep && (
                <span className="sr-only"> (unavailable)</span>
              )}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
