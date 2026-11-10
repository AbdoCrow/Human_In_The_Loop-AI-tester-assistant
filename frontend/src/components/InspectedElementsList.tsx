import { useId, useState } from 'react'
import type { Inspection } from '../types'
import { getElementId, getElementLabel } from '../utils/inspection'
import { EmptyState } from './EmptyState'
import { Icon } from './Icon'

interface InspectedElementsListProps {
  inspection: Inspection | null
  selectedElementIds: string[]
  isLoading: boolean
  onToggleElement: (elementId: string) => void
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
  isLoading,
  onToggleElement,
  disabled = false,
}: InspectedElementsListProps) {
  const [search, setSearch] = useState('')
  const [expandedIndex, setExpandedIndex] = useState<number | null>(null)
  const listId = useId()
  const elements = inspection?.elements ?? []
  const searchTerm = search.trim().toLocaleLowerCase()
  const visibleElements = elements
    .map((element, index) => ({ element, index }))
    .filter(({ element }) => {
      return JSON.stringify(element).toLocaleLowerCase().includes(searchTerm)
    })

  const elementIdCounts = new Map<string, number>()

  for (const element of elements) {
    const id = getElementId(element)

    if (id) {
      elementIdCounts.set(id, (elementIdCounts.get(id) ?? 0) + 1)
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
          disabled={!elements.length || isLoading}
        />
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
          <p className="elements-count" role="status">
            {searchTerm && `${visibleElements.length} of `}
            {elements.length} {elements.length === 1 ? 'element' : 'elements'}
          </p>

          {visibleElements.length === 0 ? (
            <div className="elements-empty">
              <EmptyState icon="search" title="No matching elements" />
            </div>
          ) : (
            <ul className="elements-list">
              {visibleElements.map(({ element, index }) => {
                const elementId = getElementId(element)
                const label = getElementLabel(element)
                const isSelected =
                  elementId !== null && selectedElementIds.includes(elementId)
                const isExpanded = expandedIndex === index
                const detailsId = `${listId}-details-${index}`
                let selectionUnavailable: string | undefined

                if (!elementId) {
                  selectionUnavailable = 'No element ID returned'
                } else if (elementIdCounts.get(elementId) !== 1) {
                  selectionUnavailable = 'Duplicate element ID'
                }

                return (
                  <li
                    key={`${elementId ?? 'element'}-${index}`}
                    className={`element-item ${isSelected ? 'is-selected' : ''}`}
                  >
                    <div className="element-row">
                      <label className="element-choice" title={selectionUnavailable}>
                        <input
                          type="checkbox"
                          checked={isSelected}
                          disabled={disabled || Boolean(selectionUnavailable)}
                          onChange={() => {
                            if (elementId) {
                              onToggleElement(elementId)
                            }
                          }}
                        />
                        <span className="element-label">{label}</span>
                      </label>
                      {elementId && <span className="element-id">{elementId}</span>}
                      <button
                        className="element-expand"
                        aria-label={`${isExpanded ? 'Hide' : 'Show'} details for ${label}`}
                        aria-expanded={isExpanded}
                        aria-controls={detailsId}
                        onClick={() => setExpandedIndex(isExpanded ? null : index)}
                      >
                        <Icon
                          name="arrow-right"
                          size={16}
                          className={isExpanded ? 'is-expanded' : undefined}
                        />
                      </button>
                    </div>

                    <div
                      id={detailsId}
                      className="element-details"
                      hidden={!isExpanded}
                    >
                      {selectionUnavailable && (
                        <p className="element-unavailable">{selectionUnavailable}</p>
                      )}
                      <dl>
                        {Object.entries(element).map(([field, value]) => (
                          <div className="element-detail" key={field}>
                            <dt>{formatFieldName(field)}</dt>
                            <dd>
                              <code>{formatFieldValue(value)}</code>
                            </dd>
                          </div>
                        ))}
                      </dl>
                    </div>
                  </li>
                )
              })}
            </ul>
          )}
        </>
      )}
    </>
  )
}
