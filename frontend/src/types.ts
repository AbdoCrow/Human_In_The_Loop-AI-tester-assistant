export interface BoundingBox {
  x: number
  y: number
  width: number
  height: number
}

export interface InspectionPreview {
  image_base64: string
  viewport_width: number
  viewport_height: number
  scroll_x: number
  scroll_y: number
  page_width: number
  page_height: number
}

export type InspectedElement = Record<string, unknown> & {
  bounding_box?: BoundingBox | null
}

export interface Inspection {
  inspection_id: string
  url: string
  inspected_at: string
  elements: InspectedElement[]
  preview: InspectionPreview | null
}

export interface CreatedSession {
  session_id: string
}

export interface SessionSnapshot {
  inspections: Inspection[]
  selected_element_ids: string[]
  inspection_id: string | null
  testing_goal: string | null
  assistant_messages: AssistantMessage[]
}

export interface AssistantUsage {
  model: string | null
  total_tokens: number | null
  tokens_estimated: boolean | null
  response_time_ms: number | null
}

export interface AssistantMessage {
  role: 'user' | 'assistant' | 'unknown'
  text: string
  inspection_id: string | null
  selected_element_ids: string[] | null
  needs_clarification: boolean | null
  usage: AssistantUsage | null
}

export interface AssistantRequest {
  session_id: string
  inspection_id: string
  selected_element_ids: string[]
  message: string
}

export interface AssistantReply {
  reply: string
  needs_clarification: boolean
  usage: AssistantUsage
}

export type InspectionRequestStatus =
  | 'idle'
  | 'loading-session'
  | 'creating-session'
  | 'inspecting'
