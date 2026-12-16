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

/** Member 1's grounded evidence, separated by how certain it is. */
export interface EvidenceSummary {
  observed_facts: string[]
  confirmed_business_rules: string[]
  explicit_assumptions: string[]
}

export interface ClarificationMeta {
  missing_detail_type: 'expected_outcome' | 'business_rule' | 'test_data' | 'scope' | null
  relevant_element_ids: string[]
}

export interface ToolAuditEntry {
  hop: number
  agent_role: string
  tool_name: string
  status: string
}

export interface AssistantWorkflow {
  stage: WorkflowStage
  revision: number
  inspection_id: string
  cases: TestCase[]
  approved_ids: string[]
  /** The goal these cases were designed for. */
  testing_goal?: string | null
  // Shown once the backend's `public_workflow()` exposes them (Member 3);
  // until then they are absent and the UI hides them.
  evidence_summary?: EvidenceSummary | null
  clarification_meta?: ClarificationMeta | null
  tool_audit_log?: ToolAuditEntry[]
}

export type ReviewAction = 'approve_cases' | 'reopen_cases'
export interface AssistantAction {
  action: 'design' | 'clarify' | 'load_plan' | ReviewAction
  revision?: number
  /** Only for `load_plan`. */
  plan_version_id?: string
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
