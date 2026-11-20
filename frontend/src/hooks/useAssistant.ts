import { useEffect, useRef, useState } from 'react'
import { requestAssistantReply } from '../api/client'
import type { AssistantMessage, Inspection, SessionSnapshot } from '../types'
import { getElementId } from '../utils/inspection'
import { useScopeSync } from './useScopeSync'

interface UseAssistantOptions {
  sessionId: string | null
  inspection: Inspection | null
  selectedElementIds: string[]
  savedSession: SessionSnapshot | null
  isWorkspaceBusy: boolean
  canSaveScopeAutomatically: boolean
}

type RequestKind = 'goal' | 'message'

interface PendingRequest {
  inspectionId: string
  kind: RequestKind
}

interface RequestError {
  inspectionId: string
  message: string
}

interface ClarificationContext {
  previousRequirements: string | null
  question: string | null
}

export function useAssistant({
  sessionId,
  inspection,
  selectedElementIds,
  savedSession,
  isWorkspaceBusy,
  canSaveScopeAutomatically,
}: UseAssistantOptions) {
  const [goals, setGoals] = useState(() => new Map<string, string>())
  const [draftMessages, setDraftMessages] = useState(() => new Map<string, string>())
  const [allMessages, setAllMessages] = useState<AssistantMessage[]>([])
  const [pendingRequest, setPendingRequest] = useState<PendingRequest | null>(null)
  const [requestError, setRequestError] = useState<RequestError | null>(null)
  const activeRequest = useRef<AbortController | null>(null)
  const clarifications = useRef(new Map<string, ClarificationContext>())

  const inspectionId = inspection?.inspection_id ?? null
  const goal = inspectionId ? goals.get(inspectionId) ?? '' : ''
  const draftMessage = inspectionId ? draftMessages.get(inspectionId) ?? '' : ''
  const messages = inspectionId
    ? allMessages.filter((message) => message.inspection_id === inspectionId)
    : []
  const error = requestError?.inspectionId === inspectionId
    ? requestError.message
    : null
  const isSending = pendingRequest !== null
  const scope = useScopeSync({
    sessionId,
    inspection,
    selectedElementIds,
    goal,
    savedSession,
    isEnabled: canSaveScopeAutomatically && !isWorkspaceBusy && !isSending,
  })

  useEffect(() => {
    setGoals(new Map())
    setDraftMessages(new Map())
    setAllMessages([])
    setRequestError(null)
    setPendingRequest(null)
    clarifications.current.clear()

    return () => {
      activeRequest.current?.abort()
      activeRequest.current = null
    }
  }, [sessionId])

  useEffect(() => {
    if (!savedSession || !sessionId) {
      return
    }

    let savedInspectionId: string | null = null

    if (savedSession.inspection_id) {
      const matchingInspection = savedSession.inspections.find(
        (item) => item.inspection_id === savedSession.inspection_id,
      )
      savedInspectionId = matchingInspection?.inspection_id ?? null
    } else if (savedSession.inspections.length === 1) {
      savedInspectionId = savedSession.inspections[0].inspection_id
    }

    const onlyInspectionId = savedSession.inspections.length === 1
      ? savedSession.inspections[0].inspection_id
      : null

    setAllMessages(
      savedSession.assistant_messages.map((message) => ({
        ...message,
        inspection_id: message.inspection_id ?? onlyInspectionId,
      })),
    )

    if (savedInspectionId && savedSession.testing_goal !== null) {
      const contextId = savedInspectionId
      const savedGoal = savedSession.testing_goal

      setGoals((previous) => {
        const nextGoals = new Map(previous)
        nextGoals.set(contextId, previous.get(contextId) ?? savedGoal)
        return nextGoals
      })
    }
  }, [savedSession, sessionId])

  function setGoal(value: string) {
    if (!inspectionId || isSending) {
      return
    }

    setGoals((previous) => {
      const nextGoals = new Map(previous)
      nextGoals.set(inspectionId, value)
      return nextGoals
    })
  }

  function setDraftMessage(value: string) {
    if (!inspectionId || isSending) {
      return
    }

    setDraftMessages((previous) => {
      const nextDrafts = new Map(previous)
      nextDrafts.set(inspectionId, value)
      return nextDrafts
    })
  }

  async function submit(kind: RequestKind): Promise<void> {
    const text = (kind === 'goal' ? goal : draftMessage).trim()

    if (
      !sessionId ||
      !inspection ||
      !text ||
      selectedElementIds.length === 0 ||
      isWorkspaceBusy ||
      activeRequest.current
    ) {
      return
    }

    const currentInspectionId = inspection.inspection_id
    const selectedIds = [...selectedElementIds]
    const availableIds = inspection.elements.map(getElementId)
    const hasValidSelection = selectedIds.every(
      (id) => availableIds.filter((availableId) => availableId === id).length === 1,
    )

    if (!hasValidSelection) {
      setRequestError({
        inspectionId: currentInspectionId,
        message: 'Select elements from the current inspection.',
      })
      return
    }

    const contextKey = JSON.stringify([currentInspectionId, selectedIds, goal.trim()])
    const previousClarification = clarifications.current.get(contextKey)
    const question = previousClarification?.question
    // Each model call starts fresh, so a short answer needs the question it answers.
    const clarificationText = question ? 'Question: ' + question + '\nTester answer: ' + text : text
    const additionalRequirements = kind === 'message'
      ? [previousClarification?.previousRequirements, clarificationText].filter(Boolean).join('\n\n')
      : null

    if (additionalRequirements && additionalRequirements.length > 2000) {
      setRequestError({
        inspectionId: currentInspectionId,
        message: 'Clarification answers exceed 2,000 characters. Combine them in the testing goal and analyze again.',
      })
      return
    }

    const controller = new AbortController()
    activeRequest.current = controller
    setPendingRequest({ inspectionId: currentInspectionId, kind })
    setRequestError(null)

    try {
      await scope.saveCurrentScope(controller.signal)
      if (controller.signal.aborted) {
        return
      }

      const response = await requestAssistantReply(sessionId, additionalRequirements, controller.signal)

      if (controller.signal.aborted) {
        return
      }

      const submittedMessage: AssistantMessage = {
        role: 'user',
        text,
        inspection_id: currentInspectionId,
        selected_element_ids: selectedIds,
        needs_clarification: null,
        usage: null,
      }
      const assistantMessage: AssistantMessage = {
        role: 'assistant',
        text: response.content,
        inspection_id: currentInspectionId,
        selected_element_ids: selectedIds,
        needs_clarification: response.status === 'CLARIFICATION_REQUIRED',
        usage: response.usage,
        status: response.status,
        validation_errors: response.validation_errors,
      }

      // Failed submissions remain in the input instead of appearing as delivered.
      setAllMessages((previous) => [...previous, submittedMessage, assistantMessage])

      clarifications.current.set(contextKey, {
        previousRequirements: additionalRequirements,
        question: assistantMessage.needs_clarification ? response.content : null,
      })

      if (kind === 'message') {
        setDraftMessages((previous) => {
          const nextDrafts = new Map(previous)
          nextDrafts.set(currentInspectionId, '')
          return nextDrafts
        })
      }
    } catch (requestFailure) {
      if (!controller.signal.aborted) {
        setRequestError({
          inspectionId: currentInspectionId,
          message: requestFailure instanceof Error
            ? requestFailure.message
            : 'The assistant request failed.',
        })
      }
    } finally {
      if (activeRequest.current === controller) {
        activeRequest.current = null
        setPendingRequest(null)
      }
    }
  }

  return {
    goal,
    draftMessage,
    messages,
    allMessages,
    error,
    isSending,
    scopeStatus: scope.status,
    isSubmittingGoal:
      pendingRequest?.inspectionId === inspectionId &&
      pendingRequest.kind === 'goal',
    setGoal,
    setDraftMessage,
    analyzeSelection: () => submit('goal'),
    sendMessage: () => submit('message'),
  }
}
