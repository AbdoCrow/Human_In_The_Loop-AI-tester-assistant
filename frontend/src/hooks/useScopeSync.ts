import { useEffect, useRef, useState } from 'react'
import { saveScope } from '../api/client'
import type { Inspection, SessionSnapshot } from '../types'

const saveDelayMs = 500

export type ScopeSyncStatus = 'idle' | 'saving' | 'error'

interface UseScopeSyncOptions {
  sessionId: string | null
  inspection: Inspection | null
  selectedElementIds: string[]
  goal: string
  savedSession: SessionSnapshot | null
  // Scope is only saved for the inspection the browser runner currently shows.
  isEnabled: boolean
}

interface ScopeState {
  inspectionId: string
  selectedKey: string
  goal: string
}

export function useScopeSync({
  sessionId,
  inspection,
  selectedElementIds,
  goal,
  savedSession,
  isEnabled,
}: UseScopeSyncOptions) {
  const [status, setStatus] = useState<ScopeSyncStatus>('idle')
  // What the server is believed to hold, so unchanged scope is never re-sent.
  const lastSaved = useRef<ScopeState | null>(null)

  const inspectionId = inspection?.inspection_id ?? null
  const selectedKey = JSON.stringify(selectedElementIds)
  const trimmedGoal = goal.trim()

  // After a session loads, the server's copy is the starting point.
  useEffect(() => {
    if (!savedSession?.inspection_id) {
      lastSaved.current = null
      return
    }

    lastSaved.current = {
      inspectionId: savedSession.inspection_id,
      selectedKey: JSON.stringify(savedSession.selected_element_ids),
      goal: (savedSession.testing_goal ?? '').trim(),
    }
  }, [savedSession])

  useEffect(() => {
    if (!isEnabled || !sessionId || !inspectionId) {
      return
    }

    const current: ScopeState = { inspectionId, selectedKey, goal: trimmedGoal }
    const previous = lastSaved.current

    if (
      previous &&
      previous.inspectionId === current.inspectionId &&
      previous.selectedKey === current.selectedKey &&
      previous.goal === current.goal
    ) {
      setStatus('idle')
      return
    }

    // The server already starts a new inspection with an empty scope.
    if (selectedKey === '[]' && trimmedGoal === '' && previous?.inspectionId !== inspectionId) {
      lastSaved.current = current
      setStatus('idle')
      return
    }

    let isStale = false
    const timer = window.setTimeout(() => {
      const previousSaved = lastSaved.current
      lastSaved.current = current
      setStatus('saving')

      saveScope(sessionId, {
        inspection_id: inspectionId,
        selected_element_ids: JSON.parse(selectedKey) as string[],
        testing_goal: trimmedGoal || null,
      })
        .then(() => {
          if (!isStale) {
            setStatus('idle')
          }
        })
        .catch(() => {
          // Forget this attempt so the next change tries again.
          if (lastSaved.current === current) {
            lastSaved.current = previousSaved
          }

          if (!isStale) {
            setStatus('error')
          }
        })
    }, saveDelayMs)

    return () => {
      isStale = true
      window.clearTimeout(timer)
    }
  }, [isEnabled, sessionId, inspectionId, selectedKey, trimmedGoal])

  return { status }
}