import { Pause, Play, RotateCcw } from 'lucide-react'
import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { formatDateTime } from '../utils/format'
import { MAX_HOUR, type HourStore } from '../utils/hourStore'

interface Props {
  store: HourStore
  departureIso: string
  tripHours: number | null
}

/** Forecast hours advanced per real second at 1x. */
const HOURS_PER_SECOND = 2
const TICKS = [0, 12, 24, 36, 48]

/** Elapsed (ink), remaining drive time of the selected route (green), then idle forecast (grey). */
function trackGradient(pct: number, tripPct: number): string {
  const ink = '#16202b'
  const trip = '#8fc4ad'
  const idle = '#d5dce3'
  if (pct >= tripPct) return `linear-gradient(90deg, ${ink} ${pct}%, ${idle} ${pct}%)`
  return `linear-gradient(90deg, ${ink} ${pct}%, ${trip} ${pct}%, ${trip} ${tripPct}%, ${idle} ${tripPct}%)`
}

export function TimelineBar({ store, departureIso, tripHours }: Props) {
  const hour = useSyncExternalStore(store.subscribe, store.get)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState<1 | 2>(1)
  const raf = useRef<number | null>(null)

  useEffect(() => {
    if (!playing) return
    let last = performance.now()
    if (store.get() >= MAX_HOUR) store.set(0)
    const tick = (now: number) => {
      const dt = Math.min(0.1, (now - last) / 1000)
      last = now
      const next = store.get() + dt * HOURS_PER_SECOND * speed
      if (next >= MAX_HOUR) {
        store.set(MAX_HOUR)
        setPlaying(false)
        return
      }
      store.set(next)
      raf.current = requestAnimationFrame(tick)
    }
    raf.current = requestAnimationFrame(tick)
    return () => {
      if (raf.current != null) cancelAnimationFrame(raf.current)
    }
  }, [playing, speed, store])

  const at = new Date(new Date(departureIso).getTime() + hour * 3_600_000)
  const pct = (hour / MAX_HOUR) * 100
  const tripPct = tripHours != null ? Math.min(100, (tripHours / MAX_HOUR) * 100) : 0

  return (
    <div className="floating pointer-events-auto flex w-full items-center gap-3 px-3 py-2.5 sm:gap-4 sm:px-4">
      <button
        type="button"
        onClick={() => setPlaying((p) => !p)}
        className="grid size-10 shrink-0 place-items-center rounded-full bg-ink text-white hover:bg-black"
        aria-label={playing ? 'Pause forecast playback' : 'Play forecast playback'}
      >
        {playing ? <Pause className="size-4" fill="currentColor" /> : <Play className="size-4 translate-x-px" fill="currentColor" />}
      </button>
      <div className="flex shrink-0 flex-col items-center gap-0.5" role="radiogroup" aria-label="Playback speed">
        {([1, 2] as const).map((s) => (
          <button
            key={s}
            type="button"
            role="radio"
            aria-checked={speed === s}
            onClick={() => setSpeed(s)}
            className={`h-5 w-8 rounded text-[11px] font-bold ${speed === s ? 'bg-ink text-white' : 'text-ink-3 hover:text-ink'}`}
          >
            {s}x
          </button>
        ))}
      </div>

      <div className="min-w-0 flex-1">
        <div className="mb-0.5 flex items-baseline justify-between gap-2">
          <span className="truncate text-[13.5px] font-bold">
            <span className="tabular-nums">+{hour.toFixed(1)} h</span>
            <span className="ml-2 font-semibold text-ink-2">{formatDateTime(at)}</span>
          </span>
          {tripHours != null && (
            <span className="hidden shrink-0 text-[12px] font-semibold sm:inline">
              {hour <= tripHours ? (
                <span className="text-sign">Truck en route</span>
              ) : (
                <span className="text-ink-3">Arrived at +{tripHours.toFixed(1)} h</span>
              )}
            </span>
          )}
        </div>
        <div className="relative">
          <input
            type="range"
            className="range relative w-full"
            min={0}
            max={MAX_HOUR}
            step={0.05}
            value={hour}
            onChange={(e) => {
              setPlaying(false)
              store.set(Number(e.target.value))
            }}
            aria-label="Forecast hour after departure"
            aria-valuetext={`${hour.toFixed(1)} hours after departure, ${formatDateTime(at)}`}
            style={{ ['--track' as string]: trackGradient(pct, tripPct) }}
          />
          <div className="relative h-3.5 text-[10.5px] text-ink-3 tabular-nums" aria-hidden>
            {TICKS.map((t) => (
              <span
                key={t}
                className="absolute -translate-x-1/2 first:translate-x-0 last:-translate-x-full"
                style={{ left: `${(t / MAX_HOUR) * 100}%` }}
              >
                {t}h
              </span>
            ))}
          </div>
        </div>
      </div>

      <button
        type="button"
        onClick={() => {
          setPlaying(false)
          store.set(0)
        }}
        className="flex shrink-0 items-center gap-1.5 rounded-md border border-line px-2.5 py-1.5 text-[12.5px] font-bold text-ink-2 hover:text-ink"
        title="Reset to departure (0h)"
      >
        <RotateCcw className="size-3.5" aria-hidden />
        <span className="hidden sm:inline">Departure</span>
      </button>
    </div>
  )
}
