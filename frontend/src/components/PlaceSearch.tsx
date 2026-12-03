import { LoaderCircle, MapPin } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { geocode } from '../api/client'
import { useDebouncedValue } from '../hooks/useDebouncedValue'
import type { GeocodeResult, Place } from '../types/api'

export interface PlaceValue {
  text: string
  place: Place | null
}

interface Props {
  label: string
  marker: 'A' | 'B'
  value: PlaceValue
  onChange: (value: PlaceValue) => void
  error?: string
}

export function PlaceSearch({ label, marker, value, onChange, error }: Props) {
  const inputId = useId()
  const listId = useId()
  const [results, setResults] = useState<GeocodeResult[]>([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const [loading, setLoading] = useState(false)
  const [lookupFailed, setLookupFailed] = useState(false)
  const blurTimer = useRef<number | undefined>(undefined)
  const query = useDebouncedValue(value.place ? '' : value.text.trim(), 250)

  useEffect(() => {
    if (query.length < 2) {
      setResults([])
      return
    }
    const controller = new AbortController()
    setLoading(true)
    setLookupFailed(false)
    geocode(query, controller.signal)
      .then((r) => {
        setResults(r)
        setActive(r.length ? 0 : -1)
        setOpen(true)
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setResults([])
        setLookupFailed(true)
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [query])

  const choose = (r: GeocodeResult) => {
    onChange({ text: r.label, place: { label: r.label, lat: r.lat, lon: r.lon } })
    setOpen(false)
    setResults([])
  }

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (!open || results.length === 0) {
      if (e.key === 'ArrowDown' && results.length) setOpen(true)
      return
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((i) => (i + 1) % results.length)
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((i) => (i - 1 + results.length) % results.length)
    } else if (e.key === 'Enter' && active >= 0) {
      e.preventDefault()
      choose(results[active])
    } else if (e.key === 'Escape') {
      setOpen(false)
    }
  }

  const showList = open && (results.length > 0 || (!loading && query.length >= 2))

  return (
    <div className="relative">
      <label htmlFor={inputId} className="sr-only">
        {label}
      </label>
      <div className="relative">
        <span
          className={`pointer-events-none absolute top-1/2 left-2.5 grid size-5 -translate-y-1/2 place-items-center rounded-full text-[11px] font-extrabold text-white ${
            marker === 'A' ? 'bg-ink' : 'bg-sign'
          }`}
          aria-hidden
        >
          {marker}
        </span>
        <input
          id={inputId}
          role="combobox"
          aria-expanded={showList}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={showList && active >= 0 ? `${listId}-${active}` : undefined}
          aria-invalid={Boolean(error)}
          autoComplete="off"
          spellCheck={false}
          placeholder={label}
          className={`field-input pr-9 pl-9 ${error ? 'border-risk-severe' : ''}`}
          value={value.text}
          onChange={(e) => {
            onChange({ text: e.target.value, place: null })
            setOpen(true)
          }}
          onFocus={() => results.length && setOpen(true)}
          onBlur={() => {
            blurTimer.current = window.setTimeout(() => setOpen(false), 120)
          }}
          onKeyDown={onKeyDown}
        />
        <span className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-ink-3" aria-hidden>
          {loading ? <LoaderCircle className="size-4 animate-spin" /> : value.place ? <MapPin className="size-4 text-sign" /> : null}
        </span>
      </div>
      {showList && (
        <ul
          id={listId}
          role="listbox"
          className="floating absolute top-full right-0 left-0 z-30 mt-1 max-h-64 overflow-auto py-1"
          onMouseDown={() => window.clearTimeout(blurTimer.current)}
        >
          {results.length === 0 ? (
            <li className="px-3 py-2 text-[13.5px] text-ink-3">
              {lookupFailed ? 'Place search is unavailable right now.' : 'No matching places. Try a city and state.'}
            </li>
          ) : (
            results.map((r, i) => (
              <li
                key={`${r.label}-${i}`}
                id={`${listId}-${i}`}
                role="option"
                aria-selected={i === active}
                onMouseEnter={() => setActive(i)}
                onMouseDown={(e) => {
                  e.preventDefault()
                  choose(r)
                }}
                className={`cursor-pointer px-3 py-2 text-[14px] ${i === active ? 'bg-wash' : ''}`}
              >
                <span className="font-semibold">{r.label.split(',')[0]}</span>
                <span className="text-ink-3">{r.label.includes(',') ? `,${r.label.split(',').slice(1).join(',')}` : ''}</span>
              </li>
            ))
          )}
        </ul>
      )}
      {error && <p className="mt-1 text-[12.5px] font-semibold text-risk-severe">{error}</p>}
    </div>
  )
}
