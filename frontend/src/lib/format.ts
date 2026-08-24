// Small display helpers: relative/absolute time and human-readable label maps.

import type { SenderType, TicketStatus } from '../api/types'

export function timeAgo(iso: string): string {
  const seconds = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000))
  if (seconds < 60) return `${seconds}s ago`
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  const days = Math.round(hours / 24)
  return `${days}d ago`
}

export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function pct(n: number | null | undefined): string {
  if (n === null || n === undefined) return '—'
  return `${Math.round(n * 100)}%`
}

export function titleCase(value: string | null | undefined): string {
  if (!value) return '—'
  return value.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
}

export const STATUS_LABELS: Record<TicketStatus, string> = {
  open: 'Open',
  pending_agent_review: 'Needs review',
  resolved: 'Resolved',
  reopened: 'Reopened',
  human_handling: 'Handling manually',
}

export const SENDER_LABELS: Record<SenderType, string> = {
  customer: 'Customer',
  ai_draft: 'AI draft',
  ai_sent: 'AI · sent',
  human_edited: 'Agent · sent',
}

export const REASON_LABELS: Record<string, string> = {
  auto_send: 'Auto-send',
  no_grounding: 'No grounding',
  escalation_required: 'Escalation required',
  low_confidence: 'Low confidence',
}
