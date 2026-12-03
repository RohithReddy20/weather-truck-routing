import { Weight } from 'lucide-react'
import type { RouteResult } from '../types/api'
import { formatDayTime, formatDuration, formatMiles } from '../utils/format'
import { RiskBadge } from './RiskBadge'
import { RiskBar } from './RiskBar'
import { RouteShields } from './RouteShields'

interface Props {
  route: RouteResult
  selected: boolean
  onSelect: () => void
}

export function RouteCard({ route, selected, onSelect }: Props) {
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className={`group relative w-full rounded-lg border bg-white p-3.5 text-left transition-[border-color,box-shadow] ${
        selected ? 'border-ink shadow-[0_0_0_1px_var(--color-ink)]' : 'border-line hover:border-[#c2cad3]'
      }`}
    >
      <div className="flex items-start gap-3">
        <span
          className={`grid size-7 shrink-0 place-items-center rounded-md text-[14px] font-extrabold ${
            route.is_recommended ? 'bg-sign text-white' : 'bg-wash text-ink-2'
          }`}
          aria-label={`Rank ${route.rank}`}
        >
          {route.rank}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="text-[15px] font-bold">{route.label}</span>
            {route.is_recommended && (
              <span className="rounded-sm bg-sign-tint px-1.5 py-px text-[11.5px] font-bold text-sign">Recommended</span>
            )}
            <span className="ml-auto">
              <RiskBadge level={route.max_risk} />
            </span>
          </div>
          <div className="mt-1.5">
            <RouteShields name={route.name} size={26} />
          </div>
        </div>
      </div>

      <dl className="mt-3 grid grid-cols-[1fr_1fr_1.45fr_0.8fr] gap-2 border-t border-line pt-3">
        <Stat label="Distance" value={`${formatMiles(route.distance_miles, 0)} mi`} />
        <Stat label="Drive time" value={formatDuration(route.duration_seconds)} />
        <Stat label="Arrives" value={formatDayTime(route.eta_utc)} />
        <Stat label="Avg risk" value={route.average_risk.toFixed(2)} hint="0 = Low, 4 = No Travel (distance-weighted)" />
      </dl>

      <div className="mt-3">
        <RiskBar riskMiles={route.risk_miles} total={route.distance_miles} />
      </div>

      {route.load_escalated_checkpoints > 0 && (
        <p className="mt-2.5 flex items-center gap-1.5 text-[12.5px] font-semibold text-[#9a3412]">
          <Weight className="size-3.5" aria-hidden />
          Load weight raised wind risk at {route.load_escalated_checkpoints} checkpoint{route.load_escalated_checkpoints === 1 ? '' : 's'}
        </p>
      )}
    </button>
  )
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div title={hint}>
      <dt className="text-[11.5px] text-ink-3">{label}</dt>
      <dd className="mt-0.5 text-[14px] font-bold whitespace-nowrap tabular-nums">{value}</dd>
    </div>
  )
}
