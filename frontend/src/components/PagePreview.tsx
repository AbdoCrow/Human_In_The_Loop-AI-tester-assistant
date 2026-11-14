import { useState } from 'react'
import type { Inspection } from '../types'
import {
  findElementById,
  getElementId,
  getElementLabel,
  getVisibleBox,
} from '../utils/inspection'
import { EmptyState } from './EmptyState'
import { Icon } from './Icon'

interface PagePreviewProps {
  inspection: Inspection | null
  selectedElementIds: string[]
  isLoading: boolean
  disabled: boolean
  onToggleElement: (elementId: string) => void
}

export function PagePreview({
  inspection,
  selectedElementIds,
  isLoading,
  disabled,
  onToggleElement,
}: PagePreviewProps) {
  const [imageStatus, setImageStatus] = useState<'loading' | 'loaded' | 'error'>('loading')
  const preview = inspection?.preview ?? null
  const elements = inspection?.elements ?? []
  const visibleElements = elements.flatMap((element) => {
    const id = getElementId(element)
    const box = getVisibleBox(element, preview)

    if (!id || !box || !findElementById(elements, id)) {
      return []
    }

    return [{ id, box, label: getElementLabel(element) }]
  })

  // Smaller controls remain clickable when their boxes overlap a larger control.
  visibleElements.sort((first, second) => {
    return second.box.width * second.box.height - first.box.width * first.box.height
  })

  return (
    <div className="browser-frame" aria-busy={isLoading}>
      <div className="browser-toolbar">
        <div className="browser-dots" aria-hidden="true">
          <i />
          <i />
          <i />
        </div>
        <div className="browser-address">
          <Icon name="globe" size={15} />
          <span className="browser-source" title={inspection?.url}>
            {inspection?.url ?? 'No page loaded'}
          </span>
        </div>
      </div>

      {preview ? (
        <div
          className="preview-viewport"
          style={{ aspectRatio: `${preview.viewport_width} / ${preview.viewport_height}` }}
        >
          <img
            className="preview-image"
            src={`data:image/png;base64,${preview.image_base64}`}
            alt="Inspected page screenshot"
            width={preview.viewport_width}
            height={preview.viewport_height}
            draggable={false}
            onLoad={() => setImageStatus('loaded')}
            onError={() => setImageStatus('error')}
            hidden={imageStatus === 'error'}
          />
          {imageStatus === 'loaded' && visibleElements.map(({ id, label, box }) => (
            <button
              key={id}
              type="button"
              value={id}
              className={`preview-highlight ${selectedElementIds.includes(id) ? 'is-selected' : ''}`}
              style={{
                left: `${box.x / preview.viewport_width * 100}%`,
                top: `${box.y / preview.viewport_height * 100}%`,
                width: `${box.width / preview.viewport_width * 100}%`,
                height: `${box.height / preview.viewport_height * 100}%`,
              }}
              aria-label={`Select ${id}: ${label}`}
              aria-pressed={selectedElementIds.includes(id)}
              title={`${id} · ${label}`}
              disabled={isLoading || disabled}
              onClick={() => onToggleElement(id)}
            >
              <span className="preview-element-id" aria-hidden="true">
                {id}
              </span>
            </button>
          ))}
          {(isLoading || imageStatus === 'loading') && (
            <div className="preview-feedback" role="status">
              <span className="loading-spinner" aria-hidden="true" />
              {isLoading ? 'Inspecting page…' : 'Loading preview…'}
            </div>
          )}
          {imageStatus === 'error' && !isLoading && (
            <div className="preview-feedback preview-image-error" role="alert">
              Unable to display the preview.
            </div>
          )}
        </div>
      ) : (
        <div className="browser-canvas">
          {isLoading ? (
            <div className="request-loading" role="status">
              <span className="loading-spinner" aria-hidden="true" />
              Inspecting page…
            </div>
          ) : (
            <EmptyState icon="browser" title="No preview available" />
          )}
        </div>
      )}
    </div>
  )
}
