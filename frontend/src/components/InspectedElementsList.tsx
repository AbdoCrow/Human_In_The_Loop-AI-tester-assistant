import { useId, useState } from 'react'
import type { Inspection } from '../types'
import {
  findElementById,
  getElementId,
  getElementLabel,
  getVisibleBox,
  isTestableElement,
} from '../utils/inspection'
import { EmptyState } from './EmptyState'
import { Icon } from './Icon'

interface InspectedElementsListProps {
  inspection: Inspection | null
  selectedElementIds: string[]
  selectedElementId: string | null
  isLoading: boolean
  onSelectElement: (elementId: string | null) => void
  onToggleElement: (elementId: string) => void
  onSelectElements: (elementIds: string[]) => void
  disabled?: boolean
}

function formatFieldName(field: string): string {
  return field.replace(/[_-]/g, ' ')
}

function formatFieldValue(value: unknown): string {
  if (typeof value === 'string' && value.length > 0) {
    return value
  }

  return JSON.stringify(value, null, 2) ?? ''
}

export function InspectedElementsList({
  inspection,
  selectedElementIds,
  selectedElementId,
  isLoading,
  onSelectElement,
  onToggleElement,
  onSelectElements,
  disabled = false,
}: InspectedElementsListProps) {
  const [search, setSearch] = useState('')
  const selectId = useId()
  const elements = inspection?.elements ?? []
  const selectedElement = findElementById(elements, selectedElementId)
  const selectedElements = selectedElementIds.flatMap((id) => {
    const element = findElementById(elements, id)
    return element ? [{ id, label: getElementLabel(element) }] : []
  })
  const searchTerm = search.trim().toLocaleLowerCase()
  const visibleElements = elements.filter((element) => {
    const id = getElementId(element)
    const isSelected = id !== null && selectedElementIds.includes(id)

    return isSelected || JSON.stringify(element).toLocaleLowerCase().includes(searchTerm)
  })

  // "Select all" follows the search, and skips elements tests cannot use.
  const selectableIds = visibleElements
    .filter((element) => isTestableElement(elements, element))
    .map((element) => getElementId(element) as string)
  const unselectedIds = selectableIds.filter((id) => !selectedElementIds.includes(id))
  const skippedCount = visibleElements.length - selectableIds.length

  let positionMessage: string | null = null

  if (selectedElement && inspection?.preview) {
    if (!selectedElement.bounding_box) {
      positionMessage = 'No position available for this element.'
    } else if (!getVisibleBox(selectedElement, inspection.preview)) {
      positionMessage = 'Outside the captured viewport.'
    }
  }

  return (
    <>
      <div className="element-search">
        <Icon name="search" size={18} />
        <input
          type="search"
          aria-label="Search observed elements"
          placeholder="Search by label, role, or element type"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          disabled={!elements.length || isLoading || disabled}
        />
      </div>

      <div className="element-picker">
        <label htmlFor={selectId}>Element</label>
        <select
          id={selectId}
          value={selectedElementId ?? ''}
          disabled={!elements.length || isLoading || disabled}
          onChange={(event) => onSelectElement(event.target.value || null)}
        >
          <option value="" disabled>Select an element</option>
          {visibleElements.map((element, index) => {
            const id = getElementId(element)
            const isSelectable = id !== null && findElementById(elements, id) !== null

            return (
              <option key={index} value={id ?? ''} disabled={!isSelectable}>
                {id}{id && ' · '}{getElementLabel(element)}
              </option>
            )
          })}
        </select>
      </div>

      {isLoading ? (
        <div className="elements-empty request-loading" role="status">
          <span className="loading-spinner" aria-hidden="true" />
          Loading elements…
        </div>
      ) : !inspection ? (
        <div className="elements-empty">
          <EmptyState
            icon="elements"
            title="No elements yet"
            description="Inspect a page to view its elements."
          />
        </div>
      ) : elements.length === 0 ? (
        <div className="elements-empty">
          <EmptyState icon="elements" title="No elements returned" />
        </div>
      ) : (
        <>
          <div className="elements-count-row">
            <p className="elements-count" role="status">
              {searchTerm && visibleElements.length + ' of '}
              {elements.length} {elements.length === 1 ? 'element' : 'elements'}
            </p>
            <button
              type="button"
              className="text-button"
              disabled={isLoading || disabled || unselectedIds.length === 0}
              title={skippedCount > 0
                ? `${skippedCount} element${skippedCount === 1 ? ' has' : 's have'} no unique, reusable locator and will be skipped.`
                : undefined}
              onClick={() => onSelectElements(unselectedIds)}
            >
              {searchTerm ? 'Select all matching' : 'Select all'}
              {unselectedIds.length > 0 && ` (${unselectedIds.length})`}
            </button>
          </div>

          {selectedElements.length > 0 && (
            <div className="inspection-selection">
              <div className="inspection-selection-heading">
                <h3>Selected elements</h3>
                <button
                  type="button"
                  className="text-button"
                  disabled={isLoading || disabled}
                  onClick={() => onSelectElement(null)}
                >
                  Clear selection
                </button>
              </div>
              <ul className="inspection-selected-elements" aria-label="Selected elements">
                {selectedElements.map(({ id, label }) => (
                  <li key={id}>
                    <button
                      type="button"
                      className={`selected-element-details ${selectedElementId === id ? 'is-active' : ''}`}
                      aria-label={`View ${id}: ${label}`}
                      aria-pressed={selectedElementId === id}
                      disabled={isLoading || disabled}
                      onClick={() => onSelectElement(id)}
                    >
                      <span className="element-id">{id}</span>
                      <span className="element-label">{label}</span>
                    </button>
                    <button
                      type="button"
                      className="text-button selected-element-remove"
                      aria-label={`Remove ${id}: ${label}`}
                      disabled={isLoading || disabled}
                      onClick={() => onToggleElement(id)}
                    >
                      Remove
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {selectedElement ? (
            <section
              className="element-details"
              aria-labelledby="locator-details-title"
            >
              <h3 id="locator-details-title">Locator details</h3>
              {positionMessage && (
                <p className="element-position-status" role="status">
                  {positionMessage}
                </p>
              )}
              <dl>
                {Object.entries(selectedElement)
                  .filter(([field]) => field !== 'bounding_box')
                  .map(([field, value]) => (
                    <div className="element-detail" key={field}>
                      <dt>{formatFieldName(field)}</dt>
                      <dd>
                        <code>{formatFieldValue(value)}</code>
                      </dd>
                    </div>
                  ))}
              </dl>
            </section>
          ) : (
            <div className="elements-empty">
              <EmptyState
                icon={visibleElements.length ? 'cursor' : 'search'}
                title={visibleElements.length ? 'Select an element' : 'No matching elements'}
              />
            </div>
          )}
        </>
      )}
    </>
  )
}
