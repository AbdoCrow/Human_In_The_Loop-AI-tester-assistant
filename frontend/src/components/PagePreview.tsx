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
  const wheelTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const queuedDeltaRef = useRef({ x: 0, y: 0 })
  const [loadedImage, setLoadedImage] = useState<string | null>(null)
  const [failedImage, setFailedImage] = useState<string | null>(null)
  const [visualOffset, setVisualOffset] = useState({ x: 0, y: 0 })
  const [sliderY, setSliderY] = useState<number | null>(null)
  const preview = inspection?.preview ?? null
  const imageSource = preview ? `data:image/png;base64,${preview.image_base64}` : ''
  const hasLoadedFrame = loadedImage !== null
  const imageStatus = imageSource === failedImage ? 'error'
    : (imageSource === loadedImage || hasLoadedFrame) ? 'loaded' : 'loading'
  const maxScrollY = preview ? Math.max(0, preview.page_height - preview.viewport_height) : 0
  const maxScrollX = preview ? Math.max(0, preview.page_width - preview.viewport_width) : 0
  const currentScrollY = sliderY ?? (preview?.scroll_y ?? 0)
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

  // Clear optimistic scroll pan once the new scrolled frame arrives from Chromium.
  useEffect(() => {
    setVisualOffset({ x: 0, y: 0 })
    setSliderY(null)
  }, [preview?.image_base64, preview?.scroll_x, preview?.scroll_y])

  useEffect(() => {
    const viewport = viewportRef.current
    if (!viewport || !preview || !canRefreshPreview || isLoading || disabled) {
      return
    }

    function flushQueuedScroll() {
      if (wheelTimerRef.current !== null) {
        clearTimeout(wheelTimerRef.current)
        wheelTimerRef.current = null
      }
      const { x, y } = queuedDeltaRef.current
      queuedDeltaRef.current = { x: 0, y: 0 }
      if (x !== 0 || y !== 0) {
        void onScrollPreview(x, y)
      }
    }

    function scrollPage(event: WheelEvent) {
      const viewportBounds = viewportRef.current?.getBoundingClientRect()
      if (event.ctrlKey || !preview || !viewportBounds?.width) {
        return
      }

      const canScroll = (event.deltaY !== 0 && maxScrollY > 0) ||
        (event.deltaX !== 0 && maxScrollX > 0)
      if (!canScroll) {
        return
      }

      // A native listener can prevent the workspace from scrolling instead of the page.
      event.preventDefault()
      const scale = preview.viewport_width / viewportBounds.width
      let units = 1
      if (event.deltaMode === WheelEvent.DOM_DELTA_LINE) {
        units = 24
      } else if (event.deltaMode === WheelEvent.DOM_DELTA_PAGE) {
        units = viewportBounds.height
      }

      const dx = maxScrollX > 0 ? event.deltaX * units * scale : 0
      const dy = maxScrollY > 0 ? event.deltaY * units * scale : 0
      const nextX = Math.max(-preview.scroll_x, Math.min(maxScrollX - preview.scroll_x, queuedDeltaRef.current.x + dx))
      const nextY = Math.max(-preview.scroll_y, Math.min(maxScrollY - preview.scroll_y, queuedDeltaRef.current.y + dy))
      queuedDeltaRef.current = { x: nextX, y: nextY }

      // Instant 60fps visual feedback while Chromium captures the settled frame.
      const maxVisualY = viewportBounds.height * 0.35
      const maxVisualX = viewportBounds.width * 0.25
      setVisualOffset({
        x: Math.max(-maxVisualX, Math.min(maxVisualX, -nextX / scale)),
        y: Math.max(-maxVisualY, Math.min(maxVisualY, -nextY / scale)),
      })

      if (Math.abs(nextY) >= preview.viewport_height * 0.65 || Math.abs(nextX) >= preview.viewport_width * 0.5) {
        flushQueuedScroll()
        return
      }
      if (wheelTimerRef.current !== null) {
        clearTimeout(wheelTimerRef.current)
      }
      wheelTimerRef.current = setTimeout(flushQueuedScroll, 80)
    }

    viewport.addEventListener('wheel', scrollPage, { passive: false })
    return () => {
      viewport.removeEventListener('wheel', scrollPage)
      if (wheelTimerRef.current !== null) {
        clearTimeout(wheelTimerRef.current)
        wheelTimerRef.current = null
      }
    }
  }, [preview, maxScrollX, maxScrollY, canRefreshPreview, isLoading, disabled, onScrollPreview])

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
          {maxScrollY > 0 && (
            <label className="preview-scroll-slider">
              <span className="preview-scroll-percent">
                {Math.round((Math.min(maxScrollY, Math.max(0, currentScrollY)) / maxScrollY) * 100)}%
              </span>
              <input
                type="range"
                aria-label="Scroll page position"
                min={0}
                max={Math.round(maxScrollY)}
                step={Math.max(10, Math.round(preview.viewport_height * 0.1))}
                value={Math.round(Math.min(maxScrollY, Math.max(0, currentScrollY)))}
                disabled={!canRefreshPreview || isLoading || disabled}
                onChange={(event) => setSliderY(Number(event.target.value))}
                onPointerUp={(event) => {
                  const target = Number(event.currentTarget.value)
                  const delta = target - preview.scroll_y
                  if (Math.abs(delta) >= 2) {
                    void onScrollPreview(0, delta)
                  }
                }}
                onKeyUp={(event) => {
                  const target = Number(event.currentTarget.value)
                  const delta = target - preview.scroll_y
                  if (Math.abs(delta) >= 2) {
                    void onScrollPreview(0, delta)
                  }
                }}
              />
            </label>
          )}
          <button
            type="button"
            className="button button-secondary button-small"
            disabled={!canRefreshPreview || isLoading || disabled || preview.scroll_y <= 0}
            onClick={() => void onScrollPreview(0, -preview.viewport_height * 0.75)}
          >
            Scroll up
          </button>
          <button
            type="button"
            className="button button-secondary button-small"
            disabled={!canRefreshPreview || isLoading || disabled ||
              preview.scroll_y >= maxScrollY - 1}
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
          <div
            className={`preview-stage ${visualOffset.x !== 0 || visualOffset.y !== 0 ? 'is-panning' : ''}`}
            style={{
              transform: visualOffset.x !== 0 || visualOffset.y !== 0
                ? `translate3d(${visualOffset.x}px, ${visualOffset.y}px, 0)`
                : undefined,
            }}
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
          </div>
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
