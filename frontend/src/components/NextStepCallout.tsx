import { Icon } from './Icon'

interface NextStepCalloutProps {
  title: string
  description?: string
  actionLabel: string
  onAction: () => void
  /** `secondary` for an optional next step, so it does not compete with the main action. */
  variant?: 'primary' | 'secondary'
}

/** A "what's next" prompt at the end of a workflow step, linking to the next page. */
export function NextStepCallout({
  title,
  description,
  actionLabel,
  onAction,
  variant = 'primary',
}: NextStepCalloutProps) {
  return (
    <section className={`next-step-callout is-${variant}`} aria-label="Next step">
      <span className="next-step-icon" aria-hidden="true">
        <Icon name="arrow-right" size={18} />
      </span>
      <div className="next-step-text">
        <strong>{title}</strong>
        {description && <p>{description}</p>}
      </div>
      <button
        type="button"
        className={`button ${variant === 'primary' ? 'button-primary' : 'button-secondary'}`}
        onClick={onAction}
      >
        {actionLabel}
        <Icon name="arrow-right" size={17} />
      </button>
    </section>
  )
}
