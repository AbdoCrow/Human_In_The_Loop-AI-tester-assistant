export type InspectedElement = Record<string, unknown>

export interface Inspection {
  inspection_id: string
  url: string
  inspected_at: string
  elements: InspectedElement[]
}

export interface CreatedSession {
  session_id: string
}

export interface SessionSnapshot {
  inspections: Inspection[]
  selected_element_ids: string[]
}

export type InspectionRequestStatus =
  | 'idle'
  | 'loading-session'
  | 'creating-session'
  | 'inspecting'
