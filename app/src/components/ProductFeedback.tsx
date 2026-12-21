import type { ReactNode } from 'react'
import { AlertCircle, Check, CircleHelp, Clock3, LoaderCircle } from 'lucide-react'

const icons = { error: AlertCircle, success: Check, warning: CircleHelp, working: LoaderCircle, neutral: Clock3 }
type Tone = keyof typeof icons

export function StatusPill({ tone = 'neutral', children }: { tone?: Tone; children: ReactNode }) {
  const Icon = icons[tone]
  return <span className="product-pill" data-tone={tone}><Icon size={14} aria-hidden="true" />{children}</span>
}

export function ProductNotice({ tone = 'neutral', children }: { tone?: Tone; children: ReactNode }) {
  const Icon = icons[tone]
  return <div className="product-notice" data-tone={tone} role={tone === 'error' ? 'alert' : 'status'}>
    <Icon size={18} aria-hidden="true" /><div>{children}</div>
  </div>
}
