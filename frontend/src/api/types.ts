// TypeScript mirrors of the FastAPI review API schemas (app/api/review.py).

export type TicketStatus =
  | 'open'
  | 'pending_agent_review'
  | 'resolved'
  | 'reopened'
  | 'human_handling'

export type SenderType = 'customer' | 'ai_draft' | 'ai_sent' | 'human_edited'

export type RoutingReason =
  | 'auto_send'
  | 'no_grounding'
  | 'escalation_required'
  | 'low_confidence'

export interface QueueRow {
  ticket_id: number
  customer_email: string
  subject: string | null
  status: TicketStatus
  category: string | null
  urgency: string | null
  message_count: number
  last_sender: SenderType | null
  last_message_preview: string | null
  has_pending_draft: boolean
  created_at: string
  updated_at: string
}

export interface TriageMeta {
  category: string | null
  urgency: string | null
  confidence: number | null
}

export interface RagMeta {
  status: string | null
  top_similarity: number | null
  sources: string[]
}

export interface ResolverMeta {
  confidence: number | null
}

export interface SupervisorMeta {
  auto_send: boolean | null
  reason: RoutingReason | string | null
}

export interface AiMeta {
  triage: TriageMeta | null
  rag: RagMeta | null
  resolver: ResolverMeta | null
  supervisor: SupervisorMeta | null
}

export interface ThreadMessage {
  id: number
  sender_type: SenderType
  body: string
  created_at: string
  ai_meta: AiMeta | null
}

export interface ThreadTicket {
  ticket_id: number
  customer_email: string
  reply_to_alias: string
  subject: string | null
  status: TicketStatus
  category: string | null
  urgency: string | null
  created_at: string
  updated_at: string
}

export interface EditSummary {
  id: number
  action: string
  edited: boolean
  similarity: number
  draft_message_id: number | null
  sent_message_id: number | null
  created_at: string
}

export interface TicketEvent {
  action: string | null
  note: string | null
  created_at: string
}

export interface ThreadView {
  ticket: ThreadTicket
  messages: ThreadMessage[]
  edits: EditSummary[]
  events: TicketEvent[]
}

export interface ActionResponse {
  ticket_id: number
  status: TicketStatus
  action: string
  sent_message_id: number | null
  edited: boolean
  similarity: number | null
}
