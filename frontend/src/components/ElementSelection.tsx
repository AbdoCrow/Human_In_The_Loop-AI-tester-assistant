import { Icon } from './Icon'

interface ElementSelectionProps {
  selectedElementIds: string[]
}

export function ElementSelection({ selectedElementIds }: ElementSelectionProps) {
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
        disabled
        title={selectionCount > 0 ? 'Unavailable' : 'Select an element first'}
      >
        Set testing goal
        <Icon name="arrow-right" size={20} />
      </button>
    </div>
  )
}
