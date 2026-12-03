import type { RiskMiles } from '../types/api'
import { formatCompactMiles } from '../utils/format'
import { RISK_COLOR, RISK_KEYS, RISK_LABEL } from '../utils/risk'

interface Props {
  riskMiles: RiskMiles
  total: number
}

/** Stacked distance-proportion bar with an exact miles breakdown. */
export function RiskBar({ riskMiles, total }: Props) {
  return (
    <div>
      <div
        className="flex h-2.5 w-full overflow-hidden rounded-full bg-wash"
        role="img"
        aria-label={RISK_KEYS.map((k) => `${RISK_LABEL[k]} ${riskMiles[k]} miles`).join(', ')}
      >
        {RISK_KEYS.map((k) =>
          riskMiles[k] > 0 ? (
            <div
              key={k}
              style={{ width: `${(riskMiles[k] / total) * 100}%`, backgroundColor: RISK_COLOR[k] }}
              className="h-full"
              title={`${RISK_LABEL[k]}: ${riskMiles[k]} mi`}
            />
          ) : null,
        )}
      </div>
      <dl className="mt-2 grid grid-cols-5 gap-1 text-[11.5px] leading-tight">
        {RISK_KEYS.map((k) => {
          const miles = riskMiles[k]
          const hazard = k !== 'low' && k !== 'moderate'
          return (
            <div key={k} className={miles === 0 ? 'opacity-45' : ''}>
              <dt className="flex items-center gap-1 text-ink-3">
                <span className="size-1.5 shrink-0 rounded-full" style={{ backgroundColor: RISK_COLOR[k] }} aria-hidden />
                <span className="truncate">{RISK_LABEL[k]}</span>
              </dt>
              <dd className={`mt-0.5 tabular-nums ${hazard && miles > 0 ? 'font-bold text-ink' : 'font-semibold text-ink-2'}`}>
                {formatCompactMiles(miles)} mi
              </dd>
            </div>
          )
        })}
      </dl>
    </div>
  )
}
