import { useState } from 'react'
import { useReply } from '../../api/tickets'
import { useAction } from '../../lib/useAction'

// Free-form reply box for when there's no AI draft to act on (a ticket the AI couldn't
// ground, or one a reviewer has taken over). Two send modes: resolve the ticket now, or keep
// it open for a back-and-forth. Success/failure surface as toasts.
export function ReplyComposer({ ticketId, hint }: { ticketId: number; hint?: string }) {
  const [text, setText] = useState('')
  const reply = useReply(ticketId)
  const run = useAction()

  const disabled = reply.isPending || text.trim() === ''
  const pendingResolve = reply.variables?.resolve

  const send = (resolve: boolean) => {
    run(() => reply.mutateAsync({ reply: text, resolve }), {
      success: resolve ? 'Reply sent — ticket resolved.' : 'Reply sent.',
      onSuccess: () => setText(''),
    })
  }

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3">
      <div className="mb-1 text-sm font-medium text-slate-700">Reply to customer</div>
      {hint && <p className="mb-2 text-xs text-slate-500">{hint}</p>}
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={5}
        placeholder="Write your reply…"
        className="w-full rounded-md border border-slate-300 p-3 text-sm focus:border-slate-500 focus:outline-none"
      />
      <div className="mt-2 flex items-center justify-end gap-2">
        <button
          onClick={() => send(false)}
          disabled={disabled}
          className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          {reply.isPending && pendingResolve === false ? 'Sending…' : 'Send & keep open'}
        </button>
        <button
          onClick={() => send(true)}
          disabled={disabled}
          className="rounded-md bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
        >
          {reply.isPending && pendingResolve === true ? 'Sending…' : 'Send & resolve'}
        </button>
      </div>
    </div>
  )
}
