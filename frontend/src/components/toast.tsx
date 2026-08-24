import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'

type ToastType = 'success' | 'error'

interface ToastInput {
  type: ToastType
  message: string
  retry?: () => void // shown as a "Try again" button on error toasts
}

interface Toast extends ToastInput {
  id: number
}

interface ToastContextValue {
  showToast: (toast: ToastInput) => void
}

const ToastContext = createContext<ToastContextValue | null>(null)

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext)
  if (!ctx) throw new Error('useToast must be used within <ToastProvider>')
  return ctx
}

let nextId = 0

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([])

  const dismiss = useCallback((id: number) => {
    setToasts((current) => current.filter((t) => t.id !== id))
  }, [])

  const showToast = useCallback(
    (toast: ToastInput) => {
      const id = (nextId += 1)
      setToasts((current) => [...current, { ...toast, id }])
      if (toast.type === 'success') {
        setTimeout(() => dismiss(id), 3500) // success auto-dismisses; errors persist
      }
    },
    [dismiss],
  )

  return (
    <ToastContext.Provider value={{ showToast }}>
      {children}
      <div className="fixed bottom-4 right-4 z-50 flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2">
        {toasts.map((toast) => (
          <ToastCard key={toast.id} toast={toast} onDismiss={() => dismiss(toast.id)} />
        ))}
      </div>
    </ToastContext.Provider>
  )
}

function ToastCard({ toast, onDismiss }: { toast: Toast; onDismiss: () => void }) {
  const success = toast.type === 'success'
  return (
    <div
      className={`rounded-lg border p-3 text-sm shadow-md ${
        success
          ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
          : 'border-red-200 bg-red-50 text-red-800'
      }`}
    >
      <div className="flex items-start gap-2">
        <span aria-hidden>{success ? '✓' : '⚠'}</span>
        <span className="flex-1">{toast.message}</span>
        <button
          onClick={onDismiss}
          className="text-slate-400 hover:text-slate-600"
          aria-label="Dismiss"
        >
          ✕
        </button>
      </div>
      {toast.retry && (
        <div className="mt-2 flex justify-end">
          <button
            onClick={() => {
              onDismiss()
              toast.retry?.()
            }}
            className="rounded-md bg-slate-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-slate-700"
          >
            Try again
          </button>
        </div>
      )}
    </div>
  )
}
