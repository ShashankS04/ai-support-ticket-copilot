import { Badge, type Tone } from './Badge'
import { STATUS_LABELS } from '../lib/format'
import type { TicketStatus } from '../api/types'

const STATUS_TONE: Record<TicketStatus, Tone> = {
  open: 'sky',
  pending_agent_review: 'amber',
  resolved: 'emerald',
  reopened: 'amber',
  human_handling: 'indigo',
}

export function StatusBadge({ status }: { status: TicketStatus }) {
  return <Badge tone={STATUS_TONE[status] ?? 'slate'}>{STATUS_LABELS[status] ?? status}</Badge>
}
