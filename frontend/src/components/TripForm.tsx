import { ArrowUpDown, LoaderCircle } from 'lucide-react'
import { useState } from 'react'
import type { AnalyzeRequest, IntervalMiles } from '../types/api'
import { formatLbs, nextQuarterHour, toLocalInputValue } from '../utils/format'
import { PRESETS, shortCity } from '../utils/presets'
import { HEAVY_LOAD_NO_TRAVEL_LBS, HEAVY_LOAD_SEVERE_LBS } from '../utils/risk'
import { PlaceSearch, type PlaceValue } from './PlaceSearch'

const LOAD_CHIPS = [20_000, 35_000, 45_000]
const INTERVALS: IntervalMiles[] = [10, 25, 50]
const MAX_LOAD = 80_000

interface Props {
  loading: boolean
  fieldError: { field?: string; message: string } | null
  onAnalyze: (request: AnalyzeRequest) => void
}

export function TripForm({ loading, fieldError, onAnalyze }: Props) {
  const [origin, setOrigin] = useState<PlaceValue>({ text: PRESETS[0].origin.label, place: PRESETS[0].origin })
  const [destination, setDestination] = useState<PlaceValue>({ text: PRESETS[0].destination.label, place: PRESETS[0].destination })
  const [departure, setDeparture] = useState(() => toLocalInputValue(nextQuarterHour()))
  const [load, setLoad] = useState<string>('42000')
  const [interval, setIntervalMiles] = useState<IntervalMiles>(25)
  const [localError, setLocalError] = useState<{ field: string; message: string } | null>(null)

  const loadNum = Number(load)
  const now = Date.now()
  const minDeparture = toLocalInputValue(new Date(now - 2 * 86_400_000))
  const maxDeparture = toLocalInputValue(new Date(now + 13 * 86_400_000))

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const err = (field: string, message: string) => setLocalError({ field, message })
    if (!origin.text.trim()) return err('origin', 'Enter an origin.')
    if (!destination.text.trim()) return err('destination', 'Enter a destination.')
    if (!Number.isFinite(loadNum) || loadNum < 0 || loadNum > MAX_LOAD || !Number.isInteger(loadNum))
      return err('load_weight_lbs', `Load must be a whole number from 0 to ${formatLbs(MAX_LOAD)}.`)
    const dep = new Date(departure)
    if (Number.isNaN(dep.getTime())) return err('departure_time', 'Choose a departure date and time.')
    setLocalError(null)
    onAnalyze({
      origin: origin.place ?? origin.text.trim(),
      destination: destination.place ?? destination.text.trim(),
      departure_time: dep.toISOString().replace(/\.\d{3}Z$/, 'Z'),
      load_weight_lbs: loadNum,
      interval_miles: interval,
    })
  }

  const errorFor = (field: string) =>
    localError?.field === field ? localError.message : fieldError?.field === field ? fieldError.message : undefined

  const heavyNoTravel = loadNum > HEAVY_LOAD_NO_TRAVEL_LBS
  const heavySevere = loadNum > HEAVY_LOAD_SEVERE_LBS

  return (
    <form onSubmit={submit} noValidate className="space-y-4">
      <fieldset className="space-y-2">
        <legend className="mb-2 text-[13px] font-bold text-ink-2">Trip</legend>
        <div className="relative space-y-2">
          <PlaceSearch label="Origin city or address" marker="A" value={origin} onChange={setOrigin} error={errorFor('origin')} />
          <PlaceSearch
            label="Destination city or address"
            marker="B"
            value={destination}
            onChange={setDestination}
            error={errorFor('destination')}
          />
          <button
            type="button"
            onClick={() => {
              setOrigin(destination)
              setDestination(origin)
            }}
            className="absolute top-[30px] right-10 z-10 grid size-7 place-items-center rounded-full border border-line bg-white text-ink-2 shadow-sm hover:text-ink"
            aria-label="Swap origin and destination"
            title="Swap origin and destination"
          >
            <ArrowUpDown className="size-3.5" />
          </button>
        </div>
        <div className="flex flex-wrap gap-1.5 pt-1" aria-label="Freight corridor presets">
          {PRESETS.map((p) => {
            const active = origin.place?.label === p.origin.label && destination.place?.label === p.destination.label
            return (
              <button
                key={p.id}
                type="button"
                onClick={() => {
                  setOrigin({ text: p.origin.label, place: p.origin })
                  setDestination({ text: p.destination.label, place: p.destination })
                }}
                className={`rounded-full border px-2.5 py-1 text-[12.5px] font-semibold transition-colors ${
                  active ? 'border-ink bg-ink text-white' : 'border-line bg-white text-ink-2 hover:border-[#c2cad3] hover:text-ink'
                }`}
              >
                {shortCity(p.origin.label)} to {shortCity(p.destination.label)}
              </button>
            )
          })}
        </div>
      </fieldset>

      <div>
        <label htmlFor="departure" className="mb-1.5 block text-[13px] font-bold text-ink-2">
          Departure
        </label>
        <input
          id="departure"
          type="datetime-local"
          className={`field-input ${errorFor('departure_time') ? 'border-risk-severe' : ''}`}
          value={departure}
          min={minDeparture}
          max={maxDeparture}
          step={900}
          onChange={(e) => setDeparture(e.target.value)}
        />
        {errorFor('departure_time') ? (
          <p className="mt-1 text-[12.5px] font-semibold text-risk-severe">{errorFor('departure_time')}</p>
        ) : (
          <p className="mt-1 text-[12px] text-ink-3">Your local time. Forecasts cover up to 13 days ahead.</p>
        )}
      </div>

      <div>
        <label htmlFor="load" className="mb-1.5 block text-[13px] font-bold text-ink-2">
          Load weight
        </label>
        <div className="flex gap-2">
          <div className="relative flex-1">
            <input
              id="load"
              type="number"
              inputMode="numeric"
              min={0}
              max={MAX_LOAD}
              step={500}
              className={`field-input pr-10 tabular-nums ${errorFor('load_weight_lbs') ? 'border-risk-severe' : ''}`}
              value={load}
              onChange={(e) => setLoad(e.target.value)}
            />
            <span className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-[13px] text-ink-3">lb</span>
          </div>
          {LOAD_CHIPS.map((lbs) => (
            <button
              key={lbs}
              type="button"
              onClick={() => setLoad(String(lbs))}
              className={`h-10 rounded-md border px-2.5 text-[13px] font-bold transition-colors ${
                loadNum === lbs ? 'border-ink bg-ink text-white' : 'border-line bg-white text-ink-2 hover:text-ink'
              }`}
            >
              {lbs / 1000}k
            </button>
          ))}
        </div>
        {errorFor('load_weight_lbs') && <p className="mt-1 text-[12.5px] font-semibold text-risk-severe">{errorFor('load_weight_lbs')}</p>}
        <div className="mt-2 flex flex-wrap gap-1.5 text-[12px]">
          <ThresholdBadge active={heavyNoTravel} text="Over 30k lb: 45–54 mph wind is No Travel" color="#A21CAF" />
          <ThresholdBadge active={heavySevere} text="Over 40k lb: 35–44 mph wind is Severe" color="#DC2626" />
        </div>
      </div>

      <div>
        <span id="interval-label" className="mb-1.5 block text-[13px] font-bold text-ink-2">
          Checkpoint spacing
        </span>
        <div role="radiogroup" aria-labelledby="interval-label" className="grid grid-cols-3 rounded-md bg-wash p-0.5">
          {INTERVALS.map((mi) => (
            <button
              key={mi}
              type="button"
              role="radio"
              aria-checked={interval === mi}
              onClick={() => setIntervalMiles(mi)}
              className={`h-8 rounded-[5px] text-[13.5px] font-bold transition-colors ${
                interval === mi ? 'bg-white text-ink shadow-[0_1px_2px_rgba(0,0,0,.12)]' : 'text-ink-3 hover:text-ink'
              }`}
            >
              Every {mi} mi
            </button>
          ))}
        </div>
      </div>

      <button
        type="submit"
        disabled={loading}
        className="flex h-11 w-full items-center justify-center gap-2 rounded-md bg-sign text-[15px] font-extrabold text-white transition-colors hover:bg-sign-strong disabled:bg-sign/70"
      >
        {loading && <LoaderCircle className="size-4 animate-spin" aria-hidden />}
        {loading ? 'Checking routes and forecasts…' : 'Analyze routes'}
      </button>
      {fieldError && !fieldError.field && (
        <p
          role="alert"
          className="rounded-md border border-risk-severe/30 bg-risk-severe/5 px-3 py-2 text-[13px] font-semibold text-[#991b1b]"
        >
          {fieldError.message}
        </p>
      )}
    </form>
  )
}

function ThresholdBadge({ active, text, color }: { active: boolean; text: string; color: string }) {
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-sm px-1.5 py-0.5 transition-colors"
      style={
        active
          ? { color, backgroundColor: `${color}14`, boxShadow: `inset 0 0 0 1px ${color}40`, fontWeight: 700 }
          : { color: '#77828e', backgroundColor: '#f3f5f7' }
      }
      title={active ? 'Applies to this load' : 'Does not apply to this load'}
    >
      <span className="size-1.5 rounded-full" style={{ backgroundColor: active ? color : '#b5bec7' }} aria-hidden />
      {text}
    </span>
  )
}
