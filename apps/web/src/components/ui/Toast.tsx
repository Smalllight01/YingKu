'use client'

import { useEffect, useState, useCallback, type ReactNode } from 'react'
import { ToastContext } from './toast-context'

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<string[]>([])

  const showToast = useCallback((msg: string) => {
    setToasts((prev) => [...prev, msg])
  }, [])

  return (
    <ToastContext.Provider value={{ showToast }}>
      {children}
      <div className="fixed bottom-8 left-1/2 z-[200] flex flex-col gap-2 pointer-events-none">
        {toasts.map((msg, i) => (
          <ToastItem key={i} message={msg} onDone={() => setToasts((prev) => prev.filter((_, j) => j !== i))} />
        ))}
      </div>
    </ToastContext.Provider>
  )
}

function ToastItem({ message, onDone }: { message: string; onDone: () => void }) {
  const [phase, setPhase] = useState<'in' | 'out'>('in')

  useEffect(() => {
    const outTimer = setTimeout(() => setPhase('out'), 2000)
    const removeTimer = setTimeout(onDone, 2300)
    return () => {
      clearTimeout(outTimer)
      clearTimeout(removeTimer)
    }
  }, [onDone])

  return (
    <div
      className="pointer-events-auto rounded-[24px] bg-surface border border-border px-7 py-3.5 text-sm text-fg shadow-[0_8px_32px_rgba(0,0,0,0.5)] whitespace-nowrap max-w-[calc(100vw-40px)]"
      style={{
        translate: '-50% 0',
        animation: phase === 'in'
          ? 'toastIn 400ms cubic-bezier(0.16, 1, 0.3, 1) forwards'
          : 'toastOut 300ms cubic-bezier(0.16, 1, 0.3, 1) forwards',
      }}
    >
      {message}
    </div>
  )
}
