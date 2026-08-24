// React Query hooks over the review API. Mutations invalidate the affected thread and the
// queue so the UI reflects the new ticket state immediately after an action.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiFetch } from './client'
import type { ActionResponse, QueueRow, ThreadView } from './types'

export interface QueueFilters {
  status?: string
  sort?: 'urgency' | 'age'
}

export function useQueue(filters: QueueFilters) {
  const params = new URLSearchParams()
  if (filters.status) params.set('status', filters.status)
  if (filters.sort) params.set('sort', filters.sort)
  const qs = params.toString()

  return useQuery({
    queryKey: ['queue', filters],
    queryFn: () => apiFetch<QueueRow[]>(`/tickets${qs ? `?${qs}` : ''}`),
  })
}

export function useThread(id: number) {
  return useQuery({
    queryKey: ['thread', id],
    queryFn: () => apiFetch<ThreadView>(`/tickets/${id}`),
    enabled: Number.isFinite(id),
  })
}

function useInvalidateTicket(id: number) {
  const qc = useQueryClient()
  return () => {
    void qc.invalidateQueries({ queryKey: ['thread', id] })
    void qc.invalidateQueries({ queryKey: ['queue'] })
  }
}

export function useApprove(id: number) {
  const invalidate = useInvalidateTicket(id)
  return useMutation({
    mutationFn: () => apiFetch<ActionResponse>(`/tickets/${id}/approve`, { method: 'POST' }),
    onSuccess: invalidate,
  })
}

export function useEditAndSend(id: number) {
  const invalidate = useInvalidateTicket(id)
  return useMutation({
    mutationFn: (reply: string) =>
      apiFetch<ActionResponse>(`/tickets/${id}/edit`, {
        method: 'POST',
        body: JSON.stringify({ reply }),
      }),
    onSuccess: invalidate,
  })
}

export function useHandle(id: number) {
  const invalidate = useInvalidateTicket(id)
  return useMutation({
    mutationFn: () => apiFetch<ActionResponse>(`/tickets/${id}/handle`, { method: 'POST' }),
    onSuccess: invalidate,
  })
}

export function useRelease(id: number) {
  const invalidate = useInvalidateTicket(id)
  return useMutation({
    mutationFn: () => apiFetch<ActionResponse>(`/tickets/${id}/release`, { method: 'POST' }),
    onSuccess: invalidate,
  })
}

export function useReply(id: number) {
  const invalidate = useInvalidateTicket(id)
  return useMutation({
    mutationFn: (vars: { reply: string; resolve: boolean }) =>
      apiFetch<ActionResponse>(`/tickets/${id}/reply`, {
        method: 'POST',
        body: JSON.stringify(vars),
      }),
    onSuccess: invalidate,
  })
}

export function useResolve(id: number) {
  const invalidate = useInvalidateTicket(id)
  return useMutation({
    mutationFn: () => apiFetch<ActionResponse>(`/tickets/${id}/resolve`, { method: 'POST' }),
    onSuccess: invalidate,
  })
}
