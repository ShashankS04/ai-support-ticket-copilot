import { useState, type ReactNode } from 'react'
import type { TicketStatus } from '../../api/types'
import { useApprove, useHandle, useRelease, useResolve } from '../../api/tickets'
import { useAction } from '../../lib/useAction'
import { EditDraftModal } from './EditDraftModal'
import { ReplyComposer } from './ReplyComposer'

const BTN = {
  primary:
    'rounded-md bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50',
  secondary:
    'rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50',
  ghost:
    'rounded-md px-3 py-2 text-sm font-medium text-slate-500 hover:bg-slate-100 disabled:opacity-50',
}

// The reviewer's action zone. What's shown depends on the ticket's state:
//  - pending_agent_review + draft  → Approve & send / Edit & send / Handle manually
//  - pending_agent_review, no draft → reply composer (resolves on send) + Handle manually
//  - human_handling                → reply composer (stays open) + Mark resolved / Release to AI
//  - anything else (resolved/open) → nothing (read-only)
// Success/failure surface as toasts; failed actions offer a "Try again" button.
export function ActionBar({
  ticketId,
  status,
  pendingDraft,
}: {
  ticketId: number
  status: TicketStatus
  pendingDraft: string | null
}) {
  const [editing, setEditing] = useState(false)
  const run = useAction()
  const approve = useApprove(ticketId)
  const handle = useHandle(ticketId)
  const release = useRelease(ticketId)
  const resolve = useResolve(ticketId)

  if (status === 'human_handling') {
    return (
      <div className="space-y-2">
        <ReplyComposer
          ticketId={ticketId}
          hint="You're handling this ticket — the AI stays paused until you release it."
        />
        <Bar>
          <p className="mr-auto text-sm text-slate-600">AI paused while you handle this ticket.</p>
          <button
            onClick={() => run(() => resolve.mutateAsync(), { success: 'Ticket resolved.' })}
            disabled={resolve.isPending}
            className={BTN.secondary}
          >
            {resolve.isPending ? 'Resolving…' : 'Resolve without reply'}
          </button>
          <button
            onClick={() =>
              run(() => release.mutateAsync(), { success: 'Released back to the AI.' })
            }
            disabled={release.isPending}
            className={BTN.primary}
          >
            {release.isPending ? 'Releasing…' : 'Release to AI'}
          </button>
        </Bar>
      </div>
    )
  }

  if (status !== 'pending_agent_review') return null

  // No AI draft to act on — the reviewer writes the reply from scratch.
  if (pendingDraft === null) {
    return (
      <ReplyComposer
        ticketId={ticketId}
        hint="No AI draft for this ticket — write a reply from scratch."
      />
    )
  }

  // A pending draft exists — the standard approve / edit / handle flow.
  return (
    <Bar>
      <button
        onClick={() =>
          run(() => approve.mutateAsync(), { success: 'Draft approved — reply sent.' })
        }
        disabled={approve.isPending}
        className={BTN.primary}
      >
        {approve.isPending ? 'Sending…' : 'Approve & send'}
      </button>
      <button onClick={() => setEditing(true)} className={BTN.secondary}>
        Edit & send
      </button>
      <button
        onClick={() => run(() => handle.mutateAsync(), { success: 'You’re now handling this ticket.' })}
        disabled={handle.isPending}
        className={BTN.ghost}
      >
        {handle.isPending ? 'Escalating…' : 'Handle manually'}
      </button>
      {editing && (
        <EditDraftModal ticketId={ticketId} initial={pendingDraft} onClose={() => setEditing(false)} />
      )}
    </Bar>
  )
}

function Bar({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
      {children}
    </div>
  )
}
