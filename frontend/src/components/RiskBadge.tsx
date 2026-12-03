import type { RiskKey } from '../types/api'
import { RISK_COLOR, RISK_LABEL } from '../utils/risk'

interface Props {
  level: RiskKey
  size?: 'sm' | 'md'
}

export function RiskBadge({ level, size = 'sm' }: Props) {
  const color = RISK_COLOR[level]
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1.5 rounded-full font-semibold whitespace-nowrap ${
        size === 'md' ? 'px-2.5 py-1 text-[13px]' : 'px-2 py-0.5 text-[12px]'
      }`}
      style={{ color: level === 'moderate' ? '#92400E' : color, backgroundColor: `${color}1A`, boxShadow: `inset 0 0 0 1px ${color}40` }}
    >
      <span className="size-2 rounded-full" style={{ backgroundColor: color }} aria-hidden />
      {RISK_LABEL[level]}
    </span>
  )
}
