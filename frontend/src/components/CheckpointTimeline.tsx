import { CloudRain, Snowflake, Weight, Wind } from 'lucide-react'
import { useEffect, useRef } from 'react'
import type { Checkpoint, RouteResult } from '../types/api'
import { formatDayTime, formatMiles } from '../utils/format'
import { RISK_COLOR } from '../utils/risk'
import { RiskBadge } from './RiskBadge'

interface Props {
  route: RouteResult
  activeIndex: number | null
  onSelect: (checkpoint: Checkpoint) => void
}

export function CheckpointTimeline({ route, activeIndex, onSelect }: Props) {
  const listRef = useRef<HTMLOListElement>(null)

  useEffect(() => {
    if (activeIndex == null) return
    const el = listRef.current?.querySelector<HTMLElement>(`[data-cp="${activeIndex}"]`)
    el?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [activeIndex])

  return (
    <section aria-label={`Checkpoints for ${route.label}`}>
      <div className="mb-2 flex items-baseline justify-between">
        <h2 className="text-[15px] font-extrabold">Checkpoints on {route.label}</h2>
        <span className="text-[12.5px] text-ink-3">{route.checkpoints.length} stops sampled</span>
      </div>
      <div className="grid grid-cols-[58px_1fr_auto] gap-x-3 border-b border-line px-2 pb-1.5 text-[11.5px] text-ink-3">
        <span>Mile</span>
        <span>ETA and conditions</span>
        <span>Risk</span>
      </div>
      <ol ref={listRef} className="relative">
        {route.checkpoints.map((cp) => {
          const active = cp.index === activeIndex
          return (
            <li key={cp.index} data-cp={cp.index}>
              <button
                type="button"
                onClick={() => onSelect(cp)}
                className={`grid w-full grid-cols-[58px_1fr_auto] items-center gap-x-3 border-b border-line/70 px-2 py-2 text-left transition-colors ${
                  active ? 'bg-wash' : 'hover:bg-wash/60'
                }`}
              >
                <span className="flex items-center gap-2 text-[13.5px] font-bold tabular-nums">
                  <span className="h-6 w-1 rounded-full" style={{ backgroundColor: RISK_COLOR[cp.risk_level] }} aria-hidden />
                  {formatMiles(cp.mile_marker, 0)}
                </span>
                <span className="min-w-0">
                  <span className="block text-[13px] font-semibold">{formatDayTime(cp.eta_utc)}</span>
                  <span className="mt-0.5 flex flex-wrap items-center gap-x-2.5 text-[12px] text-ink-2 tabular-nums">
                    <span className={`inline-flex items-center gap-1 ${cp.wind_risk !== 'low' ? 'font-bold text-ink' : ''}`}>
                      <Wind className="size-3" aria-hidden />
                      {cp.wind_mph.toFixed(0)} mph
                    </span>
                    <span className={`inline-flex items-center gap-1 ${cp.rain_risk !== 'low' ? 'font-bold text-ink' : ''}`}>
                      <CloudRain className="size-3" aria-hidden />
                      {cp.rain_in_hr.toFixed(2)}
                    </span>
                    <span className={`inline-flex items-center gap-1 ${cp.snow_risk !== 'low' ? 'font-bold text-ink' : ''}`}>
                      <Snowflake className="size-3" aria-hidden />
                      {cp.snow_in_hr.toFixed(2)}
                    </span>
                  </span>
                </span>
                <span className="flex items-center gap-1.5">
                  {cp.load_escalated && (
                    <span title="Load weight escalated wind risk" className="text-[#9a3412]">
                      <Weight className="size-3.5" aria-label="Load escalated" />
                    </span>
                  )}
                  <RiskBadge level={cp.risk_level} />
                </span>
              </button>
            </li>
          )
        })}
      </ol>
      <p className="mt-2 text-[11.5px] leading-snug text-ink-3">
        Rain and snow in inches per hour. Each checkpoint covers the miles halfway to its neighbours.
      </p>
    </section>
  )
}
