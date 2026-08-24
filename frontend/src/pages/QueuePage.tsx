import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../api/client'
import { useQueue } from '../api/tickets'
import { Spinner } from '../components/Spinner'
import { ErrorBanner } from '../components/ErrorBanner'
import { UrgencyBadge } from '../components/UrgencyBadge'
import { StatusBadge } from '../components/StatusBadge'
import { SENDER_LABELS, timeAgo, titleCase } from '../lib/format'

const STATUS_TABS: { label: string; value: string | undefined }[] = [
  { label: 'Needs review', value: 'needs_review' },
  { label: 'Open', value: 'open' },
  { label: 'Handling', value: 'human_handling' },
  { label: 'Resolved', value: 'resolved' },
  { label: 'All', value: undefined },
]

export function QueuePage() {
  const [status, setStatus] = useState<string | undefined>('needs_review')
  const [sort, setSort] = useState<'urgency' | 'age'>('urgency')
  const { data, isLoading, error } = useQueue({ status, sort })

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">Review queue</h1>
        <label className="flex items-center gap-2 text-sm text-slate-500">
          Sort
          <select
            value={sort}
            onChange={(e) => setSort(e.target.value as 'urgency' | 'age')}
            className="rounded-md border border-slate-300 bg-white px-2 py-1 text-slate-700"
          >
            <option value="urgency">Urgency</option>
            <option value="age">Age</option>
          </select>
        </label>
      </div>

      <div className="flex flex-wrap gap-1">
        {STATUS_TABS.map((tab) => {
          const active = status === tab.value
          return (
            <button
              key={tab.label}
              onClick={() => setStatus(tab.value)}
              className={`rounded-full px-3 py-1 text-sm font-medium ${
                active
                  ? 'bg-slate-900 text-white'
                  : 'bg-white text-slate-600 ring-1 ring-inset ring-slate-200 hover:bg-slate-100'
              }`}
            >
              {tab.label}
            </button>
          )
        })}
      </div>

      {isLoading && <Spinner label="Loading queue…" />}
      {error && (
        <ErrorBanner message={error instanceof ApiError ? error.message : 'Failed to load queue.'} />
      )}
      {data && data.length === 0 && (
        <div className="rounded-lg border border-dashed border-slate-300 bg-white py-16 text-center text-slate-500">
          No tickets in this view.
        </div>
      )}

      {data && data.length > 0 && (
        <ul className="space-y-2">
          {data.map((t) => (
            <li key={t.ticket_id}>
              <Link
                to={`/tickets/${t.ticket_id}`}
                className="block rounded-lg border border-slate-200 bg-white p-4 transition hover:border-slate-300 hover:shadow-sm"
              >
                <div className="flex items-start justify-between gap-4">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <UrgencyBadge urgency={t.urgency} />
                      <StatusBadge status={t.status} />
                      {t.has_pending_draft && (
                        <span className="inline-flex items-center rounded-full bg-slate-900 px-2 py-0.5 text-xs font-medium text-white">
                          AI draft ready
                        </span>
                      )}
                    </div>
                    <h2 className="mt-2 truncate font-medium text-slate-900">
                      {t.subject || '(no subject)'}
                    </h2>
                    <p className="truncate text-sm text-slate-500">
                      {t.customer_email} · {titleCase(t.category)}
                    </p>
                    {t.last_message_preview && (
                      <p className="mt-1 line-clamp-1 text-sm text-slate-400">
                        {t.last_sender && (
                          <span className="text-slate-500">{SENDER_LABELS[t.last_sender]}: </span>
                        )}
                        {t.last_message_preview}
                      </p>
                    )}
                  </div>
                  <div className="shrink-0 text-right text-xs text-slate-400">
                    <div>#{t.ticket_id}</div>
                    <div className="mt-1">{timeAgo(t.created_at)}</div>
                    <div className="mt-1">{t.message_count} msg</div>
                  </div>
                </div>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
