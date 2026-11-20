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
  status?: AssistantReplyStatus
  validation_errors?: string[]
}

export type AssistantReplyStatus =
  | 'CLARIFICATION_REQUIRED'
  | 'TEST_CASES_READY'
  | 'WORKFLOW_UPDATED'

export interface TestCase {
  test_id: string
  title: string
  type: 'Positive' | 'Negative' | 'Boundary'
  priority: 'High' | 'Medium' | 'Low'
  objective: string
  element_ids: string[]
  preconditions: string[]
  test_data: string[]
  steps: { action: string; expected_result: string }[]
  final_expected_result: string
}

export type WorkflowStage = 'clarification' | 'case_review' | 'cases_approved' | 'cases_rejected'

export interface AssistantWorkflow {
  stage: WorkflowStage
  revision: number
  inspection_id: string
  cases: TestCase[]
  approved_ids: string[]
}

export type ReviewAction = 'approve_cases'
export interface AssistantAction {
  action: 'design' | 'clarify' | ReviewAction
  revision?: number
  additional_requirements?: string
  approved_cases?: TestCase[]
}

export interface AssistantReply {
  status: AssistantReplyStatus
  content: string
  validation_errors: string[]
  usage: AssistantUsage
  workflow: AssistantWorkflow | null
}

export type InspectionRequestStatus =
  | 'idle'
  | 'loading-session'
  | 'creating-session'
  | 'inspecting'
