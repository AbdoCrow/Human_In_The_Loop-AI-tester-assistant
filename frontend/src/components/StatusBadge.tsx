import type { ReactNode } from 'react'
import type { Tone } from '../utils/phase2Format'

export function StatusBadge({ tone = 'neutral', children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`status-badge tone-${tone}`}>{children}</span>
}
