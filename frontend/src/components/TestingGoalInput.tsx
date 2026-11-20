import type { FormEvent } from 'react'
import { Icon } from './Icon'

interface TestingGoalInputProps {
  goal: string
  canAnalyze: boolean
  isBusy: boolean
  isSubmitting: boolean
  onChange: (value: string) => void
  onAnalyze: () => Promise<void>
}

export function TestingGoalInput({
  goal,
  canAnalyze,
  isBusy,
  isSubmitting,
  onChange,
  onAnalyze,
}: TestingGoalInputProps) {
  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    if (canAnalyze) {
      void onAnalyze()
    }
  }

  return (
    <form className="panel testing-goal-panel" onSubmit={handleSubmit}>
      <h2>
        <label htmlFor="testing-goal">Testing goal</label>
      </h2>
      <textarea
        id="testing-goal"
        value={goal}
        onChange={(event) => onChange(event.target.value)}
        placeholder="Describe what should happen."
        rows={4}
        maxLength={2000}
        disabled={isBusy}
        required
      />
      <button
        className="button button-primary"
        type="submit"
        disabled={!canAnalyze}
        aria-busy={isSubmitting}
      >
        {isSubmitting ? (
          <span className="loading-spinner" aria-hidden="true" />
        ) : (
          <Icon name="sparkles" size={19} />
        )}
        {isSubmitting ? 'Analyzing…' : 'Analyze selection'}
      </button>
    </form>
  )
}
