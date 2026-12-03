import { ChevronLeft, PanelLeftOpen } from 'lucide-react'
import type { ReactNode } from 'react'

interface Props {
  open: boolean
  onToggle: () => void
  children: ReactNode
}

export function DispatchPanel({ open, onToggle, children }: Props) {
  return (
    <>
      <aside
        className={`absolute inset-y-0 left-0 z-20 flex w-full max-w-[420px] flex-col border-r border-line bg-white shadow-[4px_0_24px_-12px_rgba(16,24,32,.25)] transition-transform duration-300 ease-out lg:w-[400px] ${
          open ? 'translate-x-0' : '-translate-x-full'
        }`}
        aria-label="Dispatch panel"
        aria-hidden={!open}
        inert={!open}
      >
        <header className="flex items-center gap-2.5 border-b border-line px-4 py-3">
          <img src="/favicon.svg" alt="" className="size-8" />
          <div className="min-w-0 flex-1">
            <h1 className="text-[16px] leading-tight font-extrabold">Weather-Aware Truck Routing</h1>
            <p className="text-[12.5px] leading-tight text-ink-3">Forecast at every checkpoint ETA</p>
          </div>
          <button
            type="button"
            onClick={onToggle}
            className="grid size-8 place-items-center rounded-md text-ink-3 hover:bg-wash hover:text-ink"
            aria-label="Hide dispatch panel"
          >
            <ChevronLeft className="size-5" />
          </button>
        </header>
        <div className="panel-scroll flex-1 overflow-y-auto overscroll-contain px-4 pt-4 pb-28 lg:pb-8">{children}</div>
      </aside>
      {!open && (
        <button
          type="button"
          onClick={onToggle}
          className="floating absolute top-3 left-3 z-20 flex items-center gap-2 px-3 py-2 text-[13.5px] font-bold"
          aria-label="Show dispatch panel"
        >
          <PanelLeftOpen className="size-4" aria-hidden />
          Dispatch
        </button>
      )}
    </>
  )
}
