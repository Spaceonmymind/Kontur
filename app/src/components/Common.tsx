import type { ReactNode } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { CheckCircle2, X } from 'lucide-react'

export function TerminalDialog({ open, onOpenChange, title, description, children, wide = false, restoreFocus }: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description?: string
  children: ReactNode
  wide?: boolean
  restoreFocus?: () => void
}) {
  return <Dialog.Root open={open} onOpenChange={onOpenChange}>
    <Dialog.Portal>
      <Dialog.Overlay className="dialog-overlay" />
      <Dialog.Content onCloseAutoFocus={restoreFocus ? event => { event.preventDefault(); restoreFocus() } : undefined} className={`dialog-content ${wide ? 'dialog-wide' : ''}`}>
        <div className="dialog-header">
          <div><Dialog.Title>{title}</Dialog.Title>{description && <Dialog.Description>{description}</Dialog.Description>}</div>
          <Dialog.Close className="icon-button" aria-label="Закрыть диалог"><X size={18} /></Dialog.Close>
        </div>
        {children}
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>
}

export function Toast({ message, onClose }: { message: string; onClose: () => void }) {
  return <div className="toast" role="status"><CheckCircle2 size={17} /><span>{message}</span><button onClick={onClose} aria-label="Закрыть уведомление"><X size={16} /></button></div>
}
