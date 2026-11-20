import { useCallback, useEffect, useRef, useState } from 'react'
import { saveScope } from '../api/client'
import type { Inspection, SessionSnapshot } from '../types'

const saveDelayMs = 500

interface UseScopeSyncOptions {
  sessionId: string | null
  inspection: Inspection | null
  selectedElementIds: string[]
  goal: string
  savedSession: SessionSnapshot | null
  isEnabled: boolean
}

export function useScopeSync({
  sessionId,
  inspection,
  selectedElementIds,
  goal,
  savedSession,
  isEnabled,
}: UseScopeSyncOptions) {
  const [status, setStatus] = useState<'idle' | 'saving' | 'error'>('idle')
  const lastSaved = useRef<string | null>(null)
  const saveQueue = useRef<Promise<void>>(Promise.resolve())
  const inspectionId = inspection?.inspection_id ?? null
  const selectedKey = JSON.stringify(selectedElementIds)
  const trimmedGoal = goal.trim()

  useEffect(() => {
    lastSaved.current = savedSession?.inspection_id
      ? JSON.stringify([
          sessionId,
          savedSession.inspection_id,
          JSON.stringify(savedSession.selected_element_ids),
          (savedSession.testing_goal ?? '').trim(),
        ])
      : null
  }, [sessionId, savedSession])

  const saveCurrentScope = useCallback((signal?: AbortSignal): Promise<void> => {
    if (!sessionId || !inspectionId) {
      return Promise.resolve()
    }

    const scopeKey = JSON.stringify([sessionId, inspectionId, selectedKey, trimmedGoal])

    // Finish older writes before saving the scope the assistant will read.
    const saving = saveQueue.current.then(async () => {
      if (signal?.aborted || lastSaved.current === scopeKey) {
        return
      }

      await saveScope(sessionId, {
        inspection_id: inspectionId,
        selected_element_ids: JSON.parse(selectedKey) as string[],
        testing_goal: trimmedGoal || null,
      })
      lastSaved.current = scopeKey
    })
    saveQueue.current = saving.catch(() => {})
    return saving
  }, [sessionId, inspectionId, selectedKey, trimmedGoal])

  useEffect(() => {
    setStatus('idle')
    if (!isEnabled || !sessionId || !inspectionId) {
      return
    }

    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      setStatus('saving')
      try {
        await saveCurrentScope(controller.signal)
        if (!controller.signal.aborted) {
          setStatus('idle')
        }
      } catch {
        if (!controller.signal.aborted) {
          setStatus('error')
        }
      }
    }, saveDelayMs)

    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [isEnabled, sessionId, inspectionId, saveCurrentScope])

  return { status, saveCurrentScope }
}
