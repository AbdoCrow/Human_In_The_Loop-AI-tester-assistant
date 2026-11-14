import { useEffect, useRef, useState } from 'react'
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
  canRefreshPreview: boolean
  isRefreshingPreview: boolean
  onScrollPreview: (scrollDeltaX: number, scrollDeltaY: number) => Promise<void>
  disabled: boolean
  onToggleElement: (elementId: string) => void
}

export function PagePreview({
  inspection,
  selectedElementIds,
  isLoading,
  canRefreshPreview,
  isRefreshingPreview,
  onScrollPreview,
  disabled,
  onToggleElement,
}: PagePreviewProps) {
  const viewportRef = useRef<HTMLDivElement>(null)
  const [loadedImage, setLoadedImage] = useState<string | null>(null)
  const [failedImage, setFailedImage] = useState<string | null>(null)
  const preview = inspection?.preview ?? null
  const imageSource = preview ? `data:image/png;base64,${preview.image_base64}` : ''
  const imageStatus = imageSource === failedImage ? 'error'
    : imageSource === loadedImage ? 'loaded' : 'loading'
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

  useEffect(() => {
    const viewport = viewportRef.current
    if (!viewport || !preview || !canRefreshPreview || isLoading || disabled) {
      return
    }

    function scrollPage(event: WheelEvent) {
      const viewportBounds = viewportRef.current?.getBoundingClientRect()
      if (event.ctrlKey || !preview || !viewportBounds?.width) {
        return
      }

      const canScroll = (event.deltaY !== 0 && preview.page_height > preview.viewport_height) ||
        (event.deltaX !== 0 && preview.page_width > preview.viewport_width)
      if (!canScroll) {
        return
      }

      // A native listener can prevent the workspace from scrolling instead of the page.
      event.preventDefault()
      const scale = preview.viewport_width / viewportBounds.width
      let units = 1
      if (event.deltaMode === WheelEvent.DOM_DELTA_LINE) {
        units = 16
      } else if (event.deltaMode === WheelEvent.DOM_DELTA_PAGE) {
        units = viewportBounds.height
      }
      void onScrollPreview(event.deltaX * units * scale, event.deltaY * units * scale)
    }

    viewport.addEventListener('wheel', scrollPage, { passive: false })
    return () => viewport.removeEventListener('wheel', scrollPage)
  }, [preview, canRefreshPreview, isLoading, disabled, onScrollPreview])

  return (
    <div className="browser-frame" aria-busy={isLoading || isRefreshingPreview}>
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

      {preview && (
        <div className="preview-scroll-controls" role="group" aria-label="Page scroll controls">
          <button
            type="button"
            className="button button-secondary button-small"
            disabled={!canRefreshPreview || isLoading || isRefreshingPreview || disabled || preview.scroll_y <= 0}
            onClick={() => void onScrollPreview(0, -preview.viewport_height * 0.75)}
          >
            Scroll up
          </button>
          <button
            type="button"
            className="button button-secondary button-small"
            disabled={!canRefreshPreview || isLoading || isRefreshingPreview || disabled ||
              preview.scroll_y >= preview.page_height - preview.viewport_height - 1}
            onClick={() => void onScrollPreview(0, preview.viewport_height * 0.75)}
          >
            Scroll down
          </button>
        </div>
      )}

      {preview ? (
        <div
          className="preview-viewport"
          ref={viewportRef}
          style={{ aspectRatio: `${preview.viewport_width} / ${preview.viewport_height}` }}
        >
          <img
            className="preview-image"
            src={imageSource}
            alt="Inspected page screenshot"
            width={preview.viewport_width}
            height={preview.viewport_height}
            draggable={false}
            onLoad={() => setLoadedImage(imageSource)}
            onError={() => setFailedImage(imageSource)}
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
