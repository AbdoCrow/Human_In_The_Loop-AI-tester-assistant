import type { BoundingBox, InspectedElement, InspectionPreview } from '../types'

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

export function findElementById(
  elements: InspectedElement[],
  elementId: string | null,
): InspectedElement | null {
  if (!elementId) {
    return null
  }

  const matches = elements.filter((element) => getElementId(element) === elementId)
  return matches.length === 1 ? matches[0] : null
}

/**
 * Whether test cases can use this element: the same rule as the backend's
 * `selected_context` (one exact match and a reusable locator).
 */
export function isTestableElement(
  elements: InspectedElement[],
  element: InspectedElement,
): boolean {
  const id = getElementId(element)
  if (!id || findElementById(elements, id) !== element || element.match_count !== 1) {
    return false
  }
  const css = element.reusable_locator
  return Boolean(element.locator_strategy) ||
    (typeof css === 'string' && css.trim().length > 0 && !css.startsWith('<Locator '))
}

export function getVisibleBox(
  element: InspectedElement,
  preview: InspectionPreview | null,
): BoundingBox | null {
  const box = element.bounding_box

  if (!box || !preview) {
    return null
  }

  const left = Math.max(0, box.x)
  const top = Math.max(0, box.y)
  const right = Math.min(preview.viewport_width, box.x + box.width)
  const bottom = Math.min(preview.viewport_height, box.y + box.height)

  if (right <= left || bottom <= top) {
    return null
  }

  return { x: left, y: top, width: right - left, height: bottom - top }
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
