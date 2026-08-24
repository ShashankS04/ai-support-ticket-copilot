import type { ThreadMessage } from '../../api/types'
import { SENDER_LABELS, formatDateTime } from '../../lib/format'
import { AiReasoning } from './AiReasoning'

// Customer messages sit on the left in neutral cards; support messages on the right. A
// pending AI draft is tinted amber (awaiting a decision), a sent reply sky-blue.
export function MessageBubble({ message }: { message: ThreadMessage }) {
  const isCustomer = message.sender_type === 'customer'
  const isDraft = message.sender_type === 'ai_draft'

  const tone = isCustomer
    ? 'border-slate-200 bg-white'
    : isDraft
      ? 'border-amber-200 bg-amber-50'
      : 'border-sky-200 bg-sky-50'

  return (
    <div className={`flex ${isCustomer ? 'justify-start' : 'justify-end'}`}>
      <div className={`w-full max-w-[85%] rounded-lg border p-4 ${tone}`}>
        <div className="mb-1 flex items-center justify-between gap-2 text-xs">
          <span className="font-semibold text-slate-700">{SENDER_LABELS[message.sender_type]}</span>
          <span className="text-slate-400">{formatDateTime(message.created_at)}</span>
        </div>
        <p className="whitespace-pre-wrap text-sm text-slate-800">{message.body}</p>
        {message.ai_meta && <AiReasoning meta={message.ai_meta} />}
      </div>
    </div>
  )
}
