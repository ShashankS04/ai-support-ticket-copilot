import { Link, useParams } from 'react-router-dom'
import { ApiError } from '../api/client'
import { useThread } from '../api/tickets'
import type { EditSummary, ThreadMessage, TicketEvent } from '../api/types'
import { Spinner } from '../components/Spinner'
import { ErrorBanner } from '../components/ErrorBanner'
import { UrgencyBadge } from '../components/UrgencyBadge'
import { StatusBadge } from '../components/StatusBadge'
import { MessageBubble } from '../features/thread/MessageBubble'
import { EventLine } from '../features/thread/EventLine'
import { ActionBar } from '../features/thread/ActionBar'
import { pct, timeAgo, titleCase } from '../lib/format'

type TimelineItem =
  | { kind: 'message'; ts: number; key: string; message: ThreadMessage }
  | { kind: 'event'; ts: number; key: string; event: TicketEvent }

// Merge messages and reviewer events into one chronological timeline.
function buildTimeline(messages: ThreadMessage[], events: TicketEvent[]): TimelineItem[] {
  const items: TimelineItem[] = [
    ...messages.map(
      (m): TimelineItem => ({
        kind: 'message',
        ts: Date.parse(m.created_at),
        key: `m${m.id}`,
        message: m,
      }),
    ),
    ...events.map(
      (e, i): TimelineItem => ({
        kind: 'event',
        ts: Date.parse(e.created_at),
        key: `e${i}`,
        event: e,
      }),
    ),
  ]
  return items.sort((a, b) => a.ts - b.ts)
}

export function ThreadPage() {
  const { id } = useParams()
  const ticketId = Number(id)
  const { data, isLoading, error } = useThread(ticketId)

  return (
    <div className="space-y-4">
      <Link to="/" className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800">
        ← Back to queue
      </Link>

      {isLoading && <Spinner label="Loading ticket…" />}
      {error && (
        <ErrorBanner
          message={error instanceof ApiError ? error.message : 'Failed to load ticket.'}
        />
      )}

      {data && (
        <>
          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-center gap-2">
              <UrgencyBadge urgency={data.ticket.urgency} />
              <StatusBadge status={data.ticket.status} />
              <span className="text-xs text-slate-400">
                #{data.ticket.ticket_id} · opened {timeAgo(data.ticket.created_at)}
              </span>
            </div>
            <h1 className="mt-2 text-lg font-semibold">
              {data.ticket.subject || '(no subject)'}
            </h1>
            <p className="text-sm text-slate-500">
              {data.ticket.customer_email} · {titleCase(data.ticket.category)}
            </p>
          </div>

          <div className="space-y-3">
            {buildTimeline(data.messages, data.events).map((item) =>
              item.kind === 'message' ? (
                <MessageBubble key={item.key} message={item.message} />
              ) : (
                <EventLine key={item.key} event={item.event} />
              ),
            )}
          </div>

          {data.edits.length > 0 && <ReviewHistory edits={data.edits} />}

          <ActionBar
            ticketId={ticketId}
            status={data.ticket.status}
            pendingDraft={latestDraft(data.messages)}
          />
        </>
      )}
    </div>
  )
}

// The pending draft to act on is the most recent ai_draft message (preserved even after an
// edit-and-send, so we only surface it as actionable via the ActionBar's status gating).
function latestDraft(messages: ThreadMessage[]): string | null {
  for (let i = messages.length - 1; i >= 0; i--) {
    if (messages[i].sender_type === 'ai_draft') return messages[i].body
  }
  return null
}

function ReviewHistory({ edits }: { edits: EditSummary[] }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <h2 className="mb-2 text-sm font-semibold text-slate-700">Review history</h2>
      <ul className="space-y-1 text-sm text-slate-600">
        {edits.map((e) => (
          <li key={e.id} className="flex flex-wrap items-center gap-x-2">
            <span className="font-medium">
              {e.action === 'approve' ? 'Approved' : 'Edited & sent'}
            </span>
            <span className="text-slate-400">·</span>
            <span>
              {e.edited
                ? `changed (${pct(e.similarity)} similar to draft)`
                : 'sent verbatim'}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}
