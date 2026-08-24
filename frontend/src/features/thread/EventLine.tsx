import type { TicketEvent } from '../../api/types'
import { formatDateTime, titleCase } from '../../lib/format'

// A subtle, centered system line in the thread timeline recording a reviewer lifecycle
// action (release / resolve / take-over) — the durable "what happened" audit note.
export function EventLine({ event }: { event: TicketEvent }) {
  const label = event.note || titleCase(event.action)
  return (
    <div className="flex items-center justify-center gap-3 py-1 text-xs text-slate-400">
      <span className="h-px w-8 bg-slate-200" />
      <span>
        {label} · {formatDateTime(event.created_at)}
      </span>
      <span className="h-px w-8 bg-slate-200" />
    </div>
  )
}
