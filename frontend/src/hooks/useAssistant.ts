import { useEffect, useRef, useState } from 'react'
import { getAssistantWorkflow, requestAssistantReply } from '../api/client'
import type { AssistantAction, AssistantMessage, AssistantWorkflow, Inspection, SessionSnapshot, TestCase } from '../types'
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

type RequestKind = AssistantAction['action']

interface PendingRequest {
  inspectionId: string
  kind: RequestKind
}

interface RequestError {
  inspectionId: string
  message: string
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
  const [workflow, setWorkflow] = useState<AssistantWorkflow | null>(null)
  const activeRequest = useRef<AbortController | null>(null)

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
  const visibleWorkflow = workflow?.inspection_id === inspectionId ? workflow : null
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
    setWorkflow(null)

    return () => {
      activeRequest.current?.abort()
      activeRequest.current = null
    }
  }, [sessionId])

  useEffect(() => {
    if (!sessionId || !inspectionId) {
      return
    }
    const controller = new AbortController()
    void getAssistantWorkflow(sessionId, inspectionId, controller.signal)
      .then((stored) => {
        if (!controller.signal.aborted && !activeRequest.current) {
          setWorkflow(stored)
        }
      })
      .catch((failure: unknown) => {
        if (!controller.signal.aborted && !activeRequest.current) {
          setRequestError({
            inspectionId,
            message: failure instanceof Error ? failure.message : 'Could not load the review.',
          })
        }
      })
    return () => controller.abort()
  }, [sessionId, inspectionId])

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

  async function submit(kind: RequestKind, approvedCases?: TestCase[]): Promise<void> {
    const text = (kind === 'clarify' ? draftMessage : goal).trim()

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

    const controller = new AbortController()
    activeRequest.current = controller
    setPendingRequest({ inspectionId: currentInspectionId, kind })
    setRequestError(null)

    try {
      await scope.saveCurrentScope(controller.signal)
      if (controller.signal.aborted) {
        return
      }

      const response = await requestAssistantReply(sessionId, {
        action: kind,
        revision: visibleWorkflow?.revision,
        additional_requirements: kind === 'clarify' ? text : undefined,
        approved_cases: approvedCases,
      }, controller.signal)

      if (controller.signal.aborted) {
        return
      }

      setWorkflow(response.workflow)
      if (kind !== 'design' && kind !== 'clarify') {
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

      if (kind === 'clarify') {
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

  /**
   * Brings a saved test plan back into review. The backend switches the session to
   * the plan's page, elements and goal, so this works from any page. Resolves to
   * true when the caller should reload the session to follow that switch.
   */
  async function loadPlan(planVersionId: string): Promise<boolean> {
    if (!sessionId || isWorkspaceBusy || activeRequest.current) {
      return false
    }
    const errorContextId = inspectionId ?? ''
    const controller = new AbortController()
    activeRequest.current = controller
    setPendingRequest({ inspectionId: errorContextId, kind: 'load_plan' })
    setRequestError(null)

    try {
      const response = await requestAssistantReply(sessionId, {
        action: 'load_plan',
        plan_version_id: planVersionId,
      }, controller.signal)
      if (controller.signal.aborted || !response.workflow) {
        return false
      }
      const loaded = response.workflow
      if (loaded.testing_goal) {
        const loadedGoal = loaded.testing_goal
        setGoals((previous) => new Map(previous).set(loaded.inspection_id, loadedGoal))
      }
      setWorkflow(loaded)
      return true
    } catch (requestFailure) {
      if (!controller.signal.aborted) {
        setRequestError({
          inspectionId: errorContextId,
          message: requestFailure instanceof Error
            ? requestFailure.message
            : 'Could not load the saved test plan.',
        })
      }
      return false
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
    workflow: visibleWorkflow,
    workflowAction: submit,
    isSubmittingGoal:
      pendingRequest?.inspectionId === inspectionId &&
      pendingRequest.kind === 'design',
    setGoal,
    setDraftMessage,
    analyzeSelection: () => submit('design'),
    loadPlan,
    sendMessage: () => submit('clarify'),
  }
}
