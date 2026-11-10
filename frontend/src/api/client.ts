import type { CreatedSession, Inspection, SessionSnapshot } from '../types'

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL ?? '').trim().replace(/\/+$/, '')
const requestTimeoutMs = 60_000

interface RequestOptions {
  method?: 'GET' | 'POST'
  body?: Record<string, unknown>
  signal?: AbortSignal
}

export class ApiError extends Error {
  constructor(message: string, public readonly status?: number) {
    super(message)
    this.name = 'ApiError'
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isNonemptyString(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0
}

function readErrorMessage(body: unknown, status: number): string {
  if (isRecord(body)) {
    if (isNonemptyString(body.detail)) {
      return body.detail
    }

    if (isNonemptyString(body.message)) {
      return body.message
    }
  }

  return `API request failed (${status}).`
}

async function requestJson(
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
  }, requestTimeoutMs)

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
    elements: value.elements,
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

export async function getSession(
  sessionId: string,
  signal?: AbortSignal,
): Promise<SessionSnapshot> {
  const response = await requestJson(`/sessions/${encodeURIComponent(sessionId)}`, {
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

  const selectedIds = response.selected_element_ids

  if (
    selectedIds !== undefined &&
    (!Array.isArray(selectedIds) || !selectedIds.every(isNonemptyString))
  ) {
    throw new ApiError('The API returned invalid selected element IDs.')
  }

  return {
    inspections,
    selected_element_ids: selectedIds ?? [],
  }
}
