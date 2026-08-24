import { Badge, type Tone } from './Badge'
import { titleCase } from '../lib/format'

const URGENCY_TONE: Record<string, Tone> = {
  low: 'emerald',
  medium: 'amber',
  high: 'red',
}

export function UrgencyBadge({ urgency }: { urgency: string | null }) {
  if (!urgency) return <Badge tone="slate">No urgency</Badge>
  return <Badge tone={URGENCY_TONE[urgency] ?? 'slate'}>{titleCase(urgency)}</Badge>
}
