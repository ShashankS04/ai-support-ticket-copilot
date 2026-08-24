import type { AiMeta } from '../../api/types'
import { titleCase } from '../../lib/format'

// Compact panel under an AI message — just the essentials a reviewer needs: the ticket
// classification and whether the reply was grounded in the knowledge base.
export function AiReasoning({ meta }: { meta: AiMeta }) {
  const { triage, rag } = meta

  return (
    <div className="mt-3 rounded-md border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
      <div className="mb-2 font-semibold uppercase tracking-wide text-slate-400">AI reasoning</div>
      <dl className="grid grid-cols-3 gap-x-4 gap-y-2">
        <Field label="Category" value={titleCase(triage?.category)} />
        <Field label="Urgency" value={titleCase(triage?.urgency)} />
        <Field label="Retrieval" value={titleCase(rag?.status)} />
      </dl>
    </div>
  )
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-slate-400">{label}</dt>
      <dd className="font-medium text-slate-700">{value}</dd>
    </div>
  )
}
