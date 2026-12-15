import type {
  AssistantAction,
  AssistantMessage,
  AssistantReply,
  AssistantUsage,
  AssistantWorkflow,
  BoundingBox,
  ClarificationMeta,
  CreatedSession,
  EvidenceSummary,
  Inspection,
  InspectionPreview,
  SessionSnapshot,
  ToolAuditEntry,
} from '../types'
import {
  isFiniteNumber,
  isNonemptyString,
  isRecord,
  oneOf,
  readCount,
  readList,
  readOptionalBoolean,
  readOptionalNumber,
  readOptionalText,
  readStringList,
  readText,
} from '../validation/guards'
import { ApiError } from './errors'

// Re-exported so existing `import { ApiError } from '../api/client'` keeps working.
export { ApiError }

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL ?? '').trim().replace(/\/+$/, '')
const requestTimeoutMs = 60_000
const assistantTimeoutMs = 200_000

/** Builds `/sessions/{sessionId}{suffix}` with the session ID URL-encoded. */
export function sessionPath(sessionId: string, suffix = ''): string {
  return `/sessions/${encodeURIComponent(sessionId)}${suffix}`
}

interface RequestOptions {
  method?: 'GET' | 'POST'
  body?: Record<string, unknown>
  signal?: AbortSignal
  timeoutMs?: number
}

function readOptionalElementIds(value: unknown): string[] | null {
  if (value === undefined || value === null) {
    return null
  }

  if (!Array.isArray(value) || !value.every(isNonemptyString)) {
    throw new ApiError('The API returned invalid selected element IDs.')
  }

  return value
}

function readAssistantUsage(value: Record<string, unknown>): AssistantUsage {
  const milliseconds = readOptionalNumber(value.response_time_ms, 'response time')
  const seconds = readOptionalNumber(value.response_time_seconds, 'response time')

  return {
    model: readOptionalText(value.model, 'model name'),
    total_tokens: readOptionalNumber(value.total_tokens, 'token count'),
    tokens_estimated: readOptionalBoolean(value.tokens_estimated, 'token estimate flag'),
    response_time_ms: milliseconds ?? (seconds === null ? null : Math.round(seconds * 1000)),
  }
}

function readSavedMessage(value: unknown): AssistantMessage {
  if (typeof value === 'string') {
    return {
      role: 'unknown',
      text: value,
      inspection_id: null,
      selected_element_ids: null,
      needs_clarification: null,
      usage: null,
    }
  }

  if (!isRecord(value)) {
    throw new ApiError('The API returned an invalid saved message.')
  }

  const text = [value.content, value.reply, value.message, value.text].find(
    (candidate) => typeof candidate === 'string',
  )

  if (typeof text !== 'string') {
    throw new ApiError('The API returned a saved message without text.')
  }

  let role: AssistantMessage['role'] = 'unknown'

  if (value.role === 'user' || value.role === 'assistant') {
    role = value.role
  } else if (typeof value.reply === 'string') {
    role = 'assistant'
  }

  return {
    role,
    text,
    inspection_id: readOptionalText(value.inspection_id, 'message inspection ID'),
    selected_element_ids: readOptionalElementIds(value.selected_element_ids),
    needs_clarification: readOptionalBoolean(value.needs_clarification, 'clarification flag'),
    usage: readAssistantUsage(isRecord(value.usage) ? value.usage : value),
  }
}

function readErrorMessage(body: unknown, status: number): string {
  if (isRecord(body)) {
    if (isNonemptyString(body.detail)) {
      return body.detail
    }

    if (isRecord(body.detail) && isNonemptyString(body.detail.message)) {
      const affected = body.detail.affected_elements
      return Array.isArray(affected) && affected.length && affected.every(isNonemptyString)
        ? `${body.detail.message} Affected elements: ${affected.join(', ')}.`
        : body.detail.message
    }

    if (isNonemptyString(body.message)) {
      return body.message
    }
  }

  return `API request failed (${status}).`
}

export async function requestJson(
  path: string,
  options: RequestOptions = {},
): Promise<unknown> {
  const controller = new AbortController()
  let timedOut = false

  function cancelRequest() {
    controller.abort()
  }

  if (options.signal?.aborted) {
    controller.abort()
  }

  options.signal?.addEventListener('abort', cancelRequest, { once: true })

  const timeout = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, options.timeoutMs ?? requestTimeoutMs)

  try {
    const headers: Record<string, string> = { Accept: 'application/json' }

    if (options.body) {
      headers['Content-Type'] = 'application/json'
    }

    const response = await fetch(`${apiBaseUrl}${path}`, {
      method: options.method ?? 'GET',
      headers,
      cache: 'no-store',
      body: options.body ? JSON.stringify(options.body) : undefined,
      signal: controller.signal,
    })

    let body: unknown

    try {
      body = await response.json()
    } catch {
      if (!response.ok) {
        throw new ApiError(
          `API request failed (${response.status}).`,
          response.status,
        )
      }

      throw new ApiError('The API did not return a valid JSON response.')
    }

    if (!response.ok) {
      throw new ApiError(readErrorMessage(body, response.status), response.status)
    }

    return body
  } catch (error) {
    if (options.signal?.aborted) {
      throw error
    }

    if (timedOut) {
      throw new ApiError('The API request timed out. Try again.')
    }

    if (error instanceof ApiError) {
      throw error
    }

    throw new ApiError('Cannot reach the API. Check its address and connection.')
  } finally {
    clearTimeout(timeout)
    options.signal?.removeEventListener('abort', cancelRequest)
  }
}

function readBoundingBox(value: unknown): BoundingBox | null {
  if (value === undefined || value === null) {
    return null
  }

  if (
    !isRecord(value) ||
    !isFiniteNumber(value.x) ||
    !isFiniteNumber(value.y) ||
    !isFiniteNumber(value.width) || value.width < 0 ||
    !isFiniteNumber(value.height) || value.height < 0
  ) {
    throw new ApiError('The API returned an invalid element position.')
  }

  return {
    x: value.x,
    y: value.y,
    width: value.width,
    height: value.height,
  }
}

function readPreview(value: unknown): InspectionPreview | null {
  if (value === undefined || value === null) {
    return null
  }

  if (
    !isRecord(value) ||
    !isNonemptyString(value.image_base64) ||
    typeof value.viewport_width !== 'number' ||
    !Number.isInteger(value.viewport_width) || value.viewport_width <= 0 ||
    typeof value.viewport_height !== 'number' ||
    !Number.isInteger(value.viewport_height) || value.viewport_height <= 0 ||
    !isFiniteNumber(value.scroll_x) ||
    !isFiniteNumber(value.scroll_y) ||
    typeof value.page_width !== 'number' ||
    !Number.isInteger(value.page_width) || value.page_width <= 0 ||
    typeof value.page_height !== 'number' ||
    !Number.isInteger(value.page_height) || value.page_height <= 0
  ) {
    throw new ApiError('The API returned an invalid page preview.')
  }

  return {
    image_base64: value.image_base64,
    viewport_width: value.viewport_width,
    viewport_height: value.viewport_height,
    scroll_x: value.scroll_x,
    scroll_y: value.scroll_y,
    page_width: value.page_width,
    page_height: value.page_height,
  }
}

function readInspection(value: unknown): Inspection {
  if (
    !isRecord(value) ||
    !isNonemptyString(value.inspection_id) ||
    !isNonemptyString(value.url) ||
    !isNonemptyString(value.inspected_at) ||
    !Array.isArray(value.elements) ||
    !value.elements.every(isRecord)
  ) {
    throw new ApiError('The API returned an incomplete inspection.')
  }

  try {
    const url = new URL(value.url)

    if (!['http:', 'https:'].includes(url.protocol)) {
      throw new Error('Unsupported URL protocol')
    }
  } catch {
    throw new ApiError('The API returned an invalid inspection URL.')
  }

  return {
    inspection_id: value.inspection_id,
    url: value.url,
    inspected_at: value.inspected_at,
    elements: value.elements.map((element) => ({
      ...element,
      bounding_box: readBoundingBox(element.bounding_box),
    })),
    preview: readPreview(value.preview),
  }
}

export async function createSession(signal?: AbortSignal): Promise<CreatedSession> {
  const response = await requestJson('/sessions', { method: 'POST', signal })

  if (!isRecord(response) || !isNonemptyString(response.session_id)) {
    throw new ApiError('The API did not return a session ID.')
  }

  return { session_id: response.session_id }
}

export async function inspectPage(
  sessionId: string,
  url: string,
  signal?: AbortSignal,
): Promise<Inspection> {
  const response = await requestJson('/inspections', {
    method: 'POST',
    body: { session_id: sessionId, url },
    signal,
  })

  return readInspection(response)
}

export async function refreshInspectionPreview(
  sessionId: string,
  inspectionId: string,
  scrollDeltaX = 0,
  scrollDeltaY = 0,
  signal?: AbortSignal,
): Promise<Inspection> {
  const response = await requestJson(`/inspections/${encodeURIComponent(inspectionId)}/preview`, {
    method: 'POST',
    body: {
      session_id: sessionId,
      scroll_delta_x: scrollDeltaX,
      scroll_delta_y: scrollDeltaY,
    },
    signal,
  })
  const inspection = readInspection(response)

  if (inspection.inspection_id !== inspectionId || !inspection.preview) {
    throw new ApiError('The API returned an incomplete or mismatched preview.')
  }

  return inspection
}

export async function getSession(
  sessionId: string,
  signal?: AbortSignal,
): Promise<SessionSnapshot> {
  const response = await requestJson(sessionPath(sessionId), {
    signal,
  })

  if (!isRecord(response) || !Array.isArray(response.inspections)) {
    throw new ApiError('The API did not return saved inspections.')
  }

  const inspections = response.inspections.map(readInspection)
  const inspectionIds = inspections.map((inspection) => inspection.inspection_id)

  if (new Set(inspectionIds).size !== inspectionIds.length) {
    throw new ApiError('The API returned duplicate inspection IDs.')
  }

  const savedMessages = response.assistant_messages

  if (savedMessages !== undefined && savedMessages !== null && !Array.isArray(savedMessages)) {
    throw new ApiError('The API returned invalid saved messages.')
  }

  return {
    inspections,
    selected_element_ids: readOptionalElementIds(response.selected_element_ids) ?? [],
    inspection_id: readOptionalText(response.inspection_id, 'session inspection ID'),
    testing_goal: readOptionalText(response.testing_goal, 'testing goal'),
    assistant_messages: (savedMessages ?? []).map(readSavedMessage),
  }
}

export async function requestAssistantReply(
  sessionId: string,
  action: AssistantAction,
  signal?: AbortSignal,
): Promise<AssistantReply> {
  const path = sessionPath(sessionId, '/assistant')
  const body = { ...action }

  if (import.meta.env.DEV) {
    console.log('POST', `${apiBaseUrl}${path}`, {
      action: body.action,
      revision: body.revision,
      approved_case_ids: body.approved_cases?.map((test) => test.test_id),
    })
  }

  const response = await requestJson(path, {
    method: 'POST',
    body,
    signal,
    timeoutMs: assistantTimeoutMs,
  })

  if (
    !isRecord(response) ||
    !isNonemptyString(response.content) ||
    (response.status !== 'CLARIFICATION_REQUIRED' && response.status !== 'TEST_CASES_READY' &&
      response.status !== 'WORKFLOW_UPDATED') ||
    !Array.isArray(response.validation_errors) ||
    !response.validation_errors.every(isNonemptyString)
  ) {
    throw new ApiError('The API returned an incomplete assistant reply.')
  }

  return {
    status: response.status,
    content: response.content,
    validation_errors: response.validation_errors,
    usage: readAssistantUsage(response),
    workflow: readWorkflow(response.workflow),
  }
}

function readWorkflow(value: unknown): AssistantWorkflow | null {
  if (value === null) {
    return null
  }
  if (!isRecord(value) || !isNonemptyString(value.stage) ||
    !isFiniteNumber(value.revision) || !isNonemptyString(value.inspection_id) ||
    !Array.isArray(value.cases) || !Array.isArray(value.approved_ids)) {
    throw new ApiError('The API returned an invalid review state.')
  }
  return {
    ...(value as unknown as AssistantWorkflow),
    evidence_summary: readEvidenceSummary(value.evidence_summary),
    clarification_meta: readClarificationMeta(value.clarification_meta),
    tool_audit_log: readToolAuditLog(value.tool_audit_log),
  }
}

function readEvidenceSummary(value: unknown): EvidenceSummary | null {
  if (value === undefined || value === null) return null
  if (!isRecord(value)) throw new ApiError('The API returned an invalid evidence summary.')
  return {
    observed_facts: readStringList(value.observed_facts, 'observed facts'),
    confirmed_business_rules: readStringList(value.confirmed_business_rules, 'confirmed rules'),
    explicit_assumptions: readStringList(value.explicit_assumptions, 'assumptions'),
  }
}

function readClarificationMeta(value: unknown): ClarificationMeta | null {
  if (value === undefined || value === null) return null
  if (!isRecord(value)) throw new ApiError('The API returned invalid clarification details.')
  const type = value.missing_detail_type
  return {
    missing_detail_type: oneOf(type, ['expected_outcome', 'business_rule', 'test_data', 'scope'] as const)
      ? type
      : null,
    relevant_element_ids: readStringList(value.relevant_element_ids, 'relevant element IDs'),
  }
}

function readToolAuditLog(value: unknown): ToolAuditEntry[] {
  return readList(value, 'tool audit log', (entry) => {
    if (!isRecord(entry)) throw new ApiError('The API returned an invalid tool audit entry.')
    return {
      hop: readCount(entry.hop ?? 0, 'tool hop'),
      agent_role: readText(entry.agent_role ?? '', 'tool agent role'),
      tool_name: readText(entry.tool_name ?? '', 'tool name'),
      status: readText(entry.status ?? '', 'tool status'),
    }
  })
}

export async function getAssistantWorkflow(
  sessionId: string,
  inspectionId: string,
  signal: AbortSignal,
): Promise<AssistantWorkflow | null> {
  const path = sessionPath(sessionId, '/assistant?inspection_id=' + encodeURIComponent(inspectionId))
  return readWorkflow(await requestJson(path, { signal }))
}

export async function saveScope(
  sessionId: string,
  scope: {
    inspection_id: string
    selected_element_ids: string[]
    testing_goal: string | null
  },
  signal?: AbortSignal,
): Promise<void> {
  const path = sessionPath(sessionId, '/scope')

  if (import.meta.env.DEV) {
    console.log('POST', `${apiBaseUrl}${path}`, {
      inspection_id: scope.inspection_id,
      selected_element_ids: scope.selected_element_ids,
      testing_goal: scope.testing_goal ? '[redacted]' : null,
    })
  }

  const response = await requestJson(path, {
    method: 'POST',
    body: scope,
    signal,
  })

  if (!isRecord(response) || !isNonemptyString(response.inspection_id)) {
    throw new ApiError('The API returned an incomplete scope.')
  }
}
