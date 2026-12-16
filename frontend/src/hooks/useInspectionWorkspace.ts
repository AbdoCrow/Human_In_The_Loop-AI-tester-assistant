import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, createSession, getSession, inspectPage, refreshInspectionPreview } from '../api/client'
import type { Inspection, InspectionRequestStatus, SessionSnapshot } from '../types'
import { findElementById, getElementId } from '../utils/inspection'

const sessionStorageKey = 'web-testing-assistant.session-id'

// Kept in localStorage (not sessionStorage) so closing the tab or restarting the
// servers reopens the last session and its history instead of starting empty.
function readStoredSessionId(): string | null {
  try {
    return window.localStorage.getItem(sessionStorageKey) ||
      window.sessionStorage.getItem(sessionStorageKey) || null
  } catch {
    return null
  }
}

function storeSessionId(sessionId: string | null) {
  try {
    if (sessionId) {
      window.localStorage.setItem(sessionStorageKey, sessionId)
    } else {
      window.localStorage.removeItem(sessionStorageKey)
    }
    window.sessionStorage.removeItem(sessionStorageKey)
  } catch {
    // The current session can still be used when browser storage is unavailable.
  }
}

function sortInspections(inspections: Inspection[]): Inspection[] {
  return [...inspections].sort((first, second) => {
    const firstTime = Date.parse(first.inspected_at)
    const secondTime = Date.parse(second.inspected_at)

    if (Number.isNaN(firstTime) || Number.isNaN(secondTime)) {
      return 0
    }

    return secondTime - firstTime
  })
}

export function useInspectionWorkspace() {
  const [sessionId, setSessionId] = useState(readStoredSessionId)
  const [inspections, setInspections] = useState<Inspection[]>([])
  const [savedSession, setSavedSession] = useState<SessionSnapshot | null>(null)
  const [activeInspectionId, setActiveInspectionId] = useState<string | null>(null)
  const [liveInspectionId, setLiveInspectionId] = useState<string | null>(null)
  const [selectionByInspection, setSelectionByInspection] = useState(
    () => new Map<string, string[]>(),
  )
  const [detailElementId, setDetailElementId] = useState<string | null>(null)
  const [url, setUrl] = useState('')
  const [status, setStatus] = useState<InspectionRequestStatus>('idle')
  const [error, setError] = useState<string | null>(null)
  const [needsSessionReload, setNeedsSessionReload] = useState(Boolean(sessionId))
  const activeRequest = useRef<AbortController | null>(null)
  const previewRequest = useRef<AbortController | null>(null)
  const pendingScroll = useRef({ x: 0, y: 0 })
  const [isRefreshingPreview, setIsRefreshingPreview] = useState(false)
  const [previewError, setPreviewError] = useState<string | null>(null)

  const activeInspection =
    inspections.find((inspection) => inspection.inspection_id === activeInspectionId) ?? null
  const selectedElementIds = activeInspectionId
    ? selectionByInspection.get(activeInspectionId) ?? []
    : []
  // Viewing locator details must not replace the other selected elements.
  const selectedElementId = detailElementId && selectedElementIds.includes(detailElementId)
    ? detailElementId
    : selectedElementIds[selectedElementIds.length - 1] ?? null
  const isBusy = status !== 'idle'
  const canRefreshPreview = activeInspectionId !== null && activeInspectionId === liveInspectionId

  const cancelPreviewRefresh = useCallback(() => {
    previewRequest.current?.abort()
    previewRequest.current = null
    pendingScroll.current = { x: 0, y: 0 }
    setIsRefreshingPreview(false)
    setPreviewError(null)
  }, [])

  const refreshPreview = useCallback(async (scrollDeltaX = 0, scrollDeltaY = 0) => {
    if (!sessionId || !activeInspectionId || activeInspectionId !== liveInspectionId || activeRequest.current) {
      return
    }

    // Accumulate wheel movements while a capture is running instead of overlapping requests.
    pendingScroll.current.x += scrollDeltaX
    pendingScroll.current.y += scrollDeltaY
    if (previewRequest.current) {
      return
    }

    const controller = new AbortController()
    previewRequest.current = controller
    setIsRefreshingPreview(true)

    try {
      do {
        const scroll = pendingScroll.current
        pendingScroll.current = { x: 0, y: 0 }
        const updatedInspection = await refreshInspectionPreview(
          sessionId, activeInspectionId, scroll.x, scroll.y, controller.signal,
        )

        if (controller.signal.aborted) {
          return
        }

        setInspections((previous) => previous.map((inspection) => {
          return inspection.inspection_id === activeInspectionId ? updatedInspection : inspection
        }))
        setSelectionByInspection((previous) => {
          const nextSelections = new Map(previous)
          const selectedIds = previous.get(activeInspectionId) ?? []
          nextSelections.set(activeInspectionId, selectedIds.filter((id) => {
            return findElementById(updatedInspection.elements, id) !== null
          }))
          return nextSelections
        })
        setPreviewError(null)
      } while (pendingScroll.current.x !== 0 || pendingScroll.current.y !== 0)
    } catch (requestError) {
      if (!controller.signal.aborted) {
        pendingScroll.current = { x: 0, y: 0 }
        setPreviewError(requestError instanceof Error ? requestError.message : 'Preview update failed.')
        if (requestError instanceof ApiError && [404, 409].includes(requestError.status ?? 0)) {
          setLiveInspectionId(null)
        }
      }
    } finally {
      if (previewRequest.current === controller) {
        previewRequest.current = null
        setIsRefreshingPreview(false)
      }
    }
  }, [sessionId, activeInspectionId, liveInspectionId])

  function applySession(snapshot: SessionSnapshot) {
    const savedInspections = sortInspections(snapshot.inspections)
    const savedContext = savedInspections.find(
      (inspection) => inspection.inspection_id === snapshot.inspection_id,
    )
    const restoredInspection = savedContext ?? savedInspections[0]

    setInspections(savedInspections)
    setActiveInspectionId(restoredInspection?.inspection_id ?? null)
    setLiveInspectionId(snapshot.inspection_id)
    setUrl(restoredInspection?.url ?? '')
    setNeedsSessionReload(false)
    setSavedSession(snapshot)

    const savedSelection = new Set(snapshot.selected_element_ids)
    const elementIdCounts = new Map<string, number>()

    const selectionContext = savedContext ? [savedContext] : savedInspections

    for (const inspection of selectionContext) {
      for (const element of inspection.elements) {
        const id = getElementId(element)

        if (id) {
          elementIdCounts.set(id, (elementIdCounts.get(id) ?? 0) + 1)
        }
      }
    }

    // Restore a selection only when its ID identifies one saved element.
    const restoredSelections = new Map<string, string[]>()

    for (const inspection of savedInspections) {
      if (savedContext && inspection.inspection_id !== savedContext.inspection_id) {
        restoredSelections.set(inspection.inspection_id, [])
        continue
      }

      const selectedIds = inspection.elements
        .map(getElementId)
        .filter((id): id is string => {
          return id !== null && savedSelection.has(id) && elementIdCounts.get(id) === 1
        })

      restoredSelections.set(inspection.inspection_id, selectedIds)
    }

    setSelectionByInspection(restoredSelections)
    setDetailElementId(null)
  }

  function handleRequestError(requestError: unknown, wasLoadingSession = false) {
    if (
      wasLoadingSession &&
      requestError instanceof ApiError &&
      requestError.status === 404
    ) {
      setSessionId(null)
      setSavedSession(null)
      setNeedsSessionReload(false)
      storeSessionId(null)
    }

    setError(
      requestError instanceof Error ? requestError.message : 'The request failed.',
    )
  }

  async function loadSavedSession() {
    if (!sessionId || activeRequest.current) {
      return
    }

    const controller = new AbortController()
    activeRequest.current = controller
    cancelPreviewRefresh()
    setStatus('loading-session')
    setError(null)

    try {
      const snapshot = await getSession(sessionId, controller.signal)

      if (!controller.signal.aborted) {
        applySession(snapshot)
      }
    } catch (requestError) {
      if (!controller.signal.aborted) {
        handleRequestError(requestError, true)
      }
    } finally {
      if (activeRequest.current === controller) {
        activeRequest.current = null
        setStatus('idle')
      }
    }
  }

  useEffect(() => {
    void loadSavedSession()

    return () => {
      activeRequest.current?.abort()
      activeRequest.current = null
      previewRequest.current?.abort()
      previewRequest.current = null
      pendingScroll.current = { x: 0, y: 0 }
    }
    // Restore the stored session once; new sessions are created only on inspection.
  }, [])

  async function inspectUrl(requestedUrl: string) {
    if (activeRequest.current || !requestedUrl.trim()) {
      return
    }

    const controller = new AbortController()
    activeRequest.current = controller
    cancelPreviewRefresh()
    setLiveInspectionId(null)
    setError(null)
    let wasLoadingSession = false

    try {
      let currentSessionId = sessionId

      if (currentSessionId && needsSessionReload) {
        setStatus('loading-session')
        wasLoadingSession = true
        const snapshot = await getSession(currentSessionId, controller.signal)

        if (controller.signal.aborted) {
          return
        }

        applySession(snapshot)
        wasLoadingSession = false
      }

      if (!currentSessionId) {
        setStatus('creating-session')
        const session = await createSession(controller.signal)

        if (controller.signal.aborted) {
          return
        }

        currentSessionId = session.session_id
        setSessionId(currentSessionId)
        setSavedSession(null)
        storeSessionId(currentSessionId)
      }

      setStatus('inspecting')
      const inspection = await inspectPage(
        currentSessionId,
        requestedUrl.trim(),
        controller.signal,
      )

      if (controller.signal.aborted) {
        return
      }

      setInspections((previous) => [
        inspection,
        ...previous.filter((item) => item.inspection_id !== inspection.inspection_id),
      ])
      setActiveInspectionId(inspection.inspection_id)
      setLiveInspectionId(inspection.inspection_id)
      setDetailElementId(null)
      setSelectionByInspection((previous) => {
        const nextSelections = new Map(previous)
        nextSelections.set(inspection.inspection_id, [])
        return nextSelections
      })
      setUrl(inspection.url)
    } catch (requestError) {
      if (!controller.signal.aborted) {
        handleRequestError(requestError, wasLoadingSession)
      }
    } finally {
      if (activeRequest.current === controller) {
        activeRequest.current = null
        setStatus('idle')
      }
    }
  }

  function selectInspection(inspectionId: string) {
    if (isBusy) {
      return
    }

    const inspection = inspections.find((item) => item.inspection_id === inspectionId)

    if (inspection) {
      cancelPreviewRefresh()
      setActiveInspectionId(inspection.inspection_id)
      setDetailElementId(null)
      setUrl(inspection.url)
    }
  }

  function selectElement(elementId: string | null) {
    if (isBusy || !activeInspection) {
      return
    }

    if (elementId && !findElementById(activeInspection.elements, elementId)) {
      return
    }

    setSelectionByInspection((previous) => {
      const nextSelections = new Map(previous)
      const selectedIds = previous.get(activeInspection.inspection_id) ?? []
      let nextIds = selectedIds

      if (!elementId) {
        nextIds = []
      } else if (!selectedIds.includes(elementId)) {
        nextIds = [...selectedIds, elementId]
      }

      nextSelections.set(activeInspection.inspection_id, nextIds)
      return nextSelections
    })
    setDetailElementId(elementId)
  }

  /** Adds every given element to the selection (keeps the ones already chosen). */
  function selectElements(elementIds: string[]) {
    if (isBusy || !activeInspection) {
      return
    }
    const valid = elementIds.filter((id) => findElementById(activeInspection.elements, id))

    setSelectionByInspection((previous) => {
      const nextSelections = new Map(previous)
      const selectedIds = previous.get(activeInspection.inspection_id) ?? []
      nextSelections.set(activeInspection.inspection_id, [
        ...selectedIds,
        ...valid.filter((id) => !selectedIds.includes(id)),
      ])
      return nextSelections
    })
  }

  function toggleElement(elementId: string) {
    if (isBusy || !activeInspection || !findElementById(activeInspection.elements, elementId)) {
      return
    }

    setSelectionByInspection((previous) => {
      const nextSelections = new Map(previous)
      const selectedIds = previous.get(activeInspection.inspection_id) ?? []
      const nextIds = selectedIds.includes(elementId)
        ? selectedIds.filter((id) => id !== elementId)
        : [...selectedIds, elementId]
      nextSelections.set(activeInspection.inspection_id, nextIds)
      return nextSelections
    })
    setDetailElementId(elementId)
  }

  return {
    sessionId,
    inspections,
    savedSession,
    activeInspection,
    selectedElementIds,
    selectedElementId,
    url,
    status,
    error,
    isBusy,
    canRefreshPreview,
    isRefreshingPreview,
    previewError,
    needsSessionReload,
    setUrl,
    inspectUrl,
    refreshPreview,
    selectInspection,
    selectElement,
    selectElements,
    toggleElement,
    loadSavedSession,
  }
}
