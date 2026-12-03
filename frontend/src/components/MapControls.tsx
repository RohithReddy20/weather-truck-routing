import { BookOpen, ChevronDown, Eye, EyeOff, Layers, X } from 'lucide-react'
import { useState } from 'react'
import { RAMPS, rampGradientCss, type HeatmapLayer } from '../utils/heatmap'
import { RISK_COLOR, RISK_KEYS, RISK_LABEL } from '../utils/risk'

export interface HeatmapSettings {
  layer: HeatmapLayer
  visible: boolean
  opacity: number
}

interface Props {
  settings: HeatmapSettings
  onChange: (next: HeatmapSettings) => void
  loadLbs: number | null
  defaultExpanded?: boolean
}

const LAYERS: { id: HeatmapLayer; label: string }[] = [
  { id: 'risk', label: 'Combined risk' },
  { id: 'wind', label: 'Wind' },
  { id: 'rain', label: 'Rain' },
  { id: 'snow', label: 'Snow' },
]

export function MapControls({ settings, onChange, loadLbs, defaultExpanded = true }: Props) {
  const [rulesOpen, setRulesOpen] = useState(false)
  const [expanded, setExpanded] = useState(defaultExpanded)
  const set = (patch: Partial<HeatmapSettings>) => onChange({ ...settings, ...patch })

  return (
    <div className={`pointer-events-auto flex flex-col gap-2 ${expanded ? 'w-[264px]' : ''}`}>
      <div className="floating p-2.5">
        <div className={`flex items-center justify-between gap-2 ${expanded ? 'mb-2' : ''}`}>
          <button
            type="button"
            onClick={() => setExpanded((e) => !e)}
            aria-expanded={expanded}
            className="flex items-center gap-1.5 text-[13px] font-extrabold"
          >
            <Layers className="size-4" aria-hidden />
            Weather overlay
            <ChevronDown className={`size-3.5 text-ink-3 transition-transform ${expanded ? 'rotate-180' : ''}`} aria-hidden />
          </button>
          <button
            type="button"
            onClick={() => set({ visible: !settings.visible })}
            aria-pressed={settings.visible}
            className={`flex items-center gap-1 rounded-md px-2 py-1 text-[12px] font-bold ${settings.visible ? 'bg-ink text-white' : 'bg-wash text-ink-2'}`}
          >
            {settings.visible ? <Eye className="size-3.5" aria-hidden /> : <EyeOff className="size-3.5" aria-hidden />}
            {settings.visible ? 'On' : 'Off'}
          </button>
        </div>
        {expanded && (
          <>
            <div role="radiogroup" aria-label="Heatmap layer" className="grid grid-cols-4 gap-0.5 rounded-md bg-wash p-0.5">
              {LAYERS.map((l) => (
                <button
                  key={l.id}
                  type="button"
                  role="radio"
                  aria-checked={settings.layer === l.id}
                  onClick={() => set({ layer: l.id, visible: true })}
                  className={`h-7 rounded-[5px] text-[12px] font-bold whitespace-nowrap ${
                    settings.layer === l.id ? 'bg-white text-ink shadow-[0_1px_2px_rgba(0,0,0,.12)]' : 'text-ink-3 hover:text-ink'
                  }`}
                >
                  {l.id === 'risk' ? 'Risk' : l.label}
                </button>
              ))}
            </div>
            <label className="mt-2 flex items-center gap-2 text-[12px] text-ink-2">
              <span className="w-12">Opacity</span>
              <input
                type="range"
                className="range flex-1"
                min={0.15}
                max={1}
                step={0.05}
                value={settings.opacity}
                onChange={(e) => set({ opacity: Number(e.target.value) })}
                aria-label="Heatmap opacity"
              />
              <span className="w-8 text-right tabular-nums">{Math.round(settings.opacity * 100)}%</span>
            </label>

            <div className="mt-2 border-t border-line pt-2">
              <Legend layer={settings.layer} loadLbs={loadLbs} />
            </div>
            <button
              type="button"
              onClick={() => setRulesOpen((o) => !o)}
              aria-expanded={rulesOpen}
              className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-md border border-line py-1 text-[12px] font-bold text-ink-2 hover:text-ink"
            >
              <BookOpen className="size-3.5" aria-hidden />
              {rulesOpen ? 'Hide risk rules' : 'Risk rules'}
            </button>
          </>
        )}
      </div>
      {expanded && rulesOpen && <RulesCard onClose={() => setRulesOpen(false)} />}
    </div>
  )
}

function Legend({ layer, loadLbs }: { layer: HeatmapLayer; loadLbs: number | null }) {
  if (layer === 'risk') {
    return (
      <div>
        <div className="mb-1 flex items-baseline justify-between text-[12px]">
          <span className="font-bold">Combined risk</span>
          {loadLbs != null && <span className="text-ink-3">at {loadLbs.toLocaleString('en-US')} lb</span>}
        </div>
        <div className="flex h-2 overflow-hidden rounded-[2px]">
          {RISK_KEYS.map((k) => (
            <div key={k} className="flex-1" style={{ backgroundColor: RISK_COLOR[k], opacity: k === 'low' ? 0.45 : 0.9 }} />
          ))}
        </div>
        <ul className="mt-1.5 flex flex-wrap gap-x-2.5 gap-y-0.5 text-[11px] text-ink-2">
          {RISK_KEYS.map((k) => (
            <li key={k} className="flex items-center gap-1">
              <span className="size-1.5 rounded-full" style={{ backgroundColor: RISK_COLOR[k] }} aria-hidden />
              {RISK_LABEL[k]}
            </li>
          ))}
        </ul>
      </div>
    )
  }
  const ramp = RAMPS[layer]
  return (
    <div>
      <div className="mb-1 flex items-baseline justify-between text-[12px]">
        <span className="font-bold">{ramp.label}</span>
        <span className="text-ink-3">{ramp.unit}</span>
      </div>
      <div className="h-2 rounded-[2px]" style={{ background: rampGradientCss(ramp) }} />
      <div className="relative mt-1 h-3.5 text-[10.5px] text-ink-2 tabular-nums">
        {ramp.ticks.map((t) => (
          <span
            key={t.v}
            className="absolute -translate-x-1/2 first:translate-x-0 last:-translate-x-full"
            style={{ left: `${(t.v / ramp.max) * 100}%` }}
          >
            {t.label}
          </span>
        ))}
      </div>
    </div>
  )
}

const RULE_ROWS: { level: (typeof RISK_KEYS)[number]; wind: string; rain: string; snow: string }[] = [
  { level: 'low', wind: '< 25', rain: '< 0.10', snow: '< 0.5' },
  { level: 'moderate', wind: '25–34', rain: '0.10–0.25', snow: '0.5–1.0' },
  { level: 'high', wind: '35–44', rain: '>0.25–0.50', snow: '>1.0–2.0' },
  { level: 'severe', wind: '45–54', rain: '>0.50–1.00', snow: '>2.0–3.0' },
  { level: 'no_travel', wind: '55+', rain: '> 1.00', snow: '> 3.0' },
]

function RulesCard({ onClose }: { onClose: () => void }) {
  return (
    <div className="floating relative p-3 text-[12px]" role="dialog" aria-label="Risk rules">
      <button type="button" onClick={onClose} className="absolute top-2 right-2 text-ink-3 hover:text-ink" aria-label="Close risk rules">
        <X className="size-4" />
      </button>
      <p className="mb-2 font-extrabold">Risk rules</p>
      <table className="w-full tabular-nums">
        <thead>
          <tr className="text-left text-[11px] text-ink-3">
            <th className="pb-1 font-semibold">Level</th>
            <th className="pb-1 font-semibold">Wind mph</th>
            <th className="pb-1 font-semibold">Rain in/hr</th>
            <th className="pb-1 font-semibold">Snow in/hr</th>
          </tr>
        </thead>
        <tbody>
          {RULE_ROWS.map((r) => (
            <tr key={r.level} className="border-t border-line">
              <td className="py-1 pr-1">
                <span className="flex items-center gap-1 font-bold">
                  <span className="size-2 rounded-full" style={{ backgroundColor: RISK_COLOR[r.level] }} />
                  {RISK_LABEL[r.level]}
                </span>
              </td>
              <td className="py-1">{r.wind}</td>
              <td className="py-1">{r.rain}</td>
              <td className="py-1">{r.snow}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <ul className="mt-2 space-y-1 border-t border-line pt-2 leading-snug text-ink-2">
        <li>Wind 45–54 mph with a load over 30,000 lb becomes No Travel.</li>
        <li>Wind 35–44 mph with a load over 40,000 lb becomes Severe.</li>
        <li>Wind 55 mph or more is No Travel at any weight.</li>
        <li>A checkpoint takes the highest of its wind, rain and snow levels.</li>
        <li className="text-ink-3">Routes rank by fewest No Travel, then Severe, then High miles, then average risk, then drive time.</li>
      </ul>
    </div>
  )
}
