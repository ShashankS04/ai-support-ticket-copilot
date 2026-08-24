import type { ReactNode } from 'react'

// A restrained palette: neutral by default, with a few semantic tones reserved for the
// signals that actually matter at a glance (urgency, status).
export type Tone = 'slate' | 'red' | 'amber' | 'emerald' | 'indigo' | 'sky'

const TONES: Record<Tone, string> = {
  slate: 'bg-slate-100 text-slate-700 ring-slate-200',
  red: 'bg-red-100 text-red-700 ring-red-200',
  amber: 'bg-amber-100 text-amber-800 ring-amber-200',
  emerald: 'bg-emerald-100 text-emerald-700 ring-emerald-200',
  indigo: 'bg-indigo-100 text-indigo-700 ring-indigo-200',
  sky: 'bg-sky-100 text-sky-700 ring-sky-200',
}

export function Badge({ tone = 'slate', children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${TONES[tone]}`}
    >
      {children}
    </span>
  )
}
