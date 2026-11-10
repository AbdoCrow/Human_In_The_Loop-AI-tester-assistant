import { Icon } from './Icon'

interface ElementSelectionProps {
  selectedElementIds: string[]
  canSetGoal: boolean
  onSetGoal: () => void
}

export function ElementSelection({
  selectedElementIds,
  canSetGoal,
  onSetGoal,
}: ElementSelectionProps) {
  const selectionCount = selectedElementIds.length
  const selectionLabel = selectionCount === 0
    ? 'No elements selected'
    : `${selectionCount} ${selectionCount === 1 ? 'element' : 'elements'} selected`

  return (
    <div className="selection-bar">
      <div className="selection-summary" role="status">
        <span className="selection-icon">
          <Icon name="checkbox" size={24} />
        </span>
        <strong>{selectionLabel}</strong>
        {selectionCount > 0 && (
          <span className="selected-element-ids">{selectedElementIds.join(', ')}</span>
        )}
      </div>
      <button
        className="button button-primary"
        disabled={!canSetGoal}
        title={selectionCount === 0 ? 'Select an element first' : undefined}
        onClick={onSetGoal}
      >
        Set testing goal
        <Icon name="arrow-right" size={20} />
      </button>
    </div>
  )
}
