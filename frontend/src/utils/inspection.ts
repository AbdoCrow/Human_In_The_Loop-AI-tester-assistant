import type { InspectedElement } from '../types'

export function getElementId(element: InspectedElement): string | null {
  for (const field of ['element_id', 'id']) {
    const value = element[field]

    if (typeof value === 'string' && value.trim()) {
      return value
    }
  }

  return null
}

export function getElementLabel(element: InspectedElement): string {
  const labelFields = ['label', 'accessible_name', 'name', 'text', 'tag_name', 'role']

  for (const field of labelFields) {
    const value = element[field]

    if (typeof value === 'string' && value.trim()) {
      return value
    }
  }

  return getElementId(element) ?? 'Unlabeled element'
}

export function formatInspectionTime(value: string): string {
  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

  return date.toLocaleString(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  })
}
