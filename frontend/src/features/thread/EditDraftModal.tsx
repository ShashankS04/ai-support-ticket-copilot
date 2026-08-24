import { useState } from 'react'
import { useEditAndSend } from '../../api/tickets'
import { useAction } from '../../lib/useAction'

// Edit & send: the textarea is pre-filled with the AI draft. Whatever is sent is diffed
// against that original on the server and logged as a human-edit eval signal. On success the
// modal closes and a toast confirms; on failure a toast offers "Try again" and the modal stays
// open so the reviewer can retry or keep editing.
export function EditDraftModal({
  ticketId,
  initial,
  onClose,
}: {
  ticketId: number
  initial: string
  onClose: () => void
}) {
  const [text, setText] = useState(initial)
  const edit = useEditAndSend(ticketId)
  const run = useAction()

  const unchanged = text.trim() === initial.trim()

  const onSend = () => {
    run(() => edit.mutateAsync(text), { success: 'Edited reply sent.', onSuccess: onClose })
  }

  return (
    <div
      className="fixed inset-0 z-10 flex items-center justify-center bg-slate-900/40 p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-2xl rounded-lg bg-white p-5 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <h3 className="text-lg font-semibold">Edit reply before sending</h3>
        <p className="mt-1 text-sm text-slate-500">
          Your final text is diffed against the AI draft and logged as an eval signal.
        </p>
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={12}
          className="mt-3 w-full rounded-md border border-slate-300 p-3 text-sm focus:border-slate-500 focus:outline-none"
        />
        {unchanged && (
          <p className="mt-2 text-xs text-amber-600">
            No changes yet — this will send the draft as-is.
          </p>
        )}
        <div className="mt-4 flex justify-end gap-2">
          <button
            onClick={onClose}
            className="rounded-md border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Cancel
          </button>
          <button
            onClick={onSend}
            disabled={edit.isPending || text.trim() === ''}
            className="rounded-md bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
          >
            {edit.isPending ? 'Sending…' : 'Send edited reply'}
          </button>
        </div>
      </div>
    </div>
  )
}
