import { LoaderCircle, Route as RouteIcon } from 'lucide-react'
import { useCallback, useMemo, useRef, useState } from 'react'
import { ApiError, analyzeRoutes } from './api/client'
import { CheckpointTimeline } from './components/CheckpointTimeline'
import { DispatchPanel } from './components/DispatchPanel'
import { MapControls, type HeatmapSettings } from './components/MapControls'
import { MapView, type CheckpointFocus } from './components/MapView'
import { RecommendationBanner } from './components/RecommendationBanner'
import { RouteCard } from './components/RouteCard'
import { TimelineBar } from './components/TimelineBar'
import { TripForm } from './components/TripForm'
import { useMediaQuery } from './hooks/useMediaQuery'
import type { AnalyzeRequest, AnalyzeResponse, Checkpoint } from './types/api'
import { createHourStore } from './utils/hourStore'

export default function App() {
  const isDesktop = useMediaQuery('(min-width: 1024px)')
  const [panelOpen, setPanelOpen] = useState(true)
  const [result, setResult] = useState<AnalyzeResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<{ field?: string; message: string } | null>(null)
  const [selectedRouteId, setSelectedRouteId] = useState<string | null>(null)
  const [focus, setFocus] = useState<CheckpointFocus | null>(null)
  const [heatmap, setHeatmap] = useState<HeatmapSettings>({ layer: 'risk', visible: true, opacity: 0.8 })
  const hourStore = useMemo(() => createHourStore(0), [])
  const inflight = useRef<AbortController | null>(null)
  const nonce = useRef(0)

  const analyze = useCallback(
    async (request: AnalyzeRequest) => {
      inflight.current?.abort()
      const controller = new AbortController()
      inflight.current = controller
      setLoading(true)
      setError(null)
      try {
        const data = await analyzeRoutes(request, controller.signal)
        setResult(data)
        setSelectedRouteId(data.recommended_route_id)
        setFocus(null)
        hourStore.set(0)
        if (!isDesktop) setPanelOpen(true)
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return
        if (err instanceof ApiError) setError({ field: err.field, message: err.message })
        else setError({ message: 'Something went wrong while analyzing routes. Try again.' })
      } finally {
        if (inflight.current === controller) {
          inflight.current = null
          setLoading(false)
        }
      }
    },
    [hourStore, isDesktop],
  )

  const selectRoute = useCallback((id: string) => {
    setSelectedRouteId(id)
    setFocus(null)
  }, [])

  const selectedRoute = result?.routes.find((r) => r.id === selectedRouteId) ?? result?.routes[0] ?? null

  const focusCheckpoint = useCallback(
    (cp: Checkpoint | number, fly: boolean) => {
      if (!selectedRoute) return
      const index = typeof cp === 'number' ? cp : cp.index
      nonce.current += 1
      setFocus({ routeId: selectedRoute.id, index, fly, nonce: nonce.current })
      if (fly && !isDesktop) setPanelOpen(false)
    },
    [selectedRoute, isDesktop],
  )

  const panelWidth = isDesktop && panelOpen ? 400 : 0
  const padding = useMemo(() => ({ left: panelWidth + 48, right: isDesktop ? 310 : 40, top: 48, bottom: 140 }), [panelWidth, isDesktop])

  return (
    <div className="relative h-full w-full overflow-hidden">
      <MapView
        result={result}
        selectedRouteId={selectedRoute?.id ?? null}
        onSelectRoute={selectRoute}
        focus={focus}
        onCheckpointSelect={(i) => focusCheckpoint(i, false)}
        heatmap={heatmap}
        hourStore={hourStore}
        padding={padding}
      />

      <DispatchPanel open={panelOpen} onToggle={() => setPanelOpen((o) => !o)}>
        <TripForm loading={loading} fieldError={error} onAnalyze={analyze} />

        {result ? (
          <div className="mt-6 space-y-4 border-t border-line pt-5">
            <RecommendationBanner result={result} />
            <section aria-label="Ranked routes" className="space-y-2.5">
              <h2 className="text-[15px] font-extrabold">Ranked routes</h2>
              {result.routes.map((route) => (
                <RouteCard key={route.id} route={route} selected={route.id === selectedRoute?.id} onSelect={() => selectRoute(route.id)} />
              ))}
            </section>
            {selectedRoute && (
              <CheckpointTimeline
                route={selectedRoute}
                activeIndex={focus?.routeId === selectedRoute.id ? focus.index : null}
                onSelect={(cp) => focusCheckpoint(cp, true)}
              />
            )}
          </div>
        ) : (
          !loading && (
            <div className="mt-6 flex gap-3 rounded-lg border border-dashed border-line p-4 text-[13.5px] leading-snug text-ink-2">
              <RouteIcon className="mt-0.5 size-5 shrink-0 text-ink-3" aria-hidden />
              <p>
                Pick a corridor and departure time, then analyze. You will get three drivable routes ranked by weather risk at each
                checkpoint ETA, with the hazard miles for your load.
              </p>
            </div>
          )
        )}
      </DispatchPanel>

      {loading && (
        <div className="pointer-events-none absolute top-4 left-1/2 z-10 -translate-x-1/2 lg:left-[calc(50%+200px)]">
          <div className="floating flex items-center gap-2 px-3.5 py-2 text-[13.5px] font-bold" role="status">
            <LoaderCircle className="size-4 animate-spin text-sign" aria-hidden />
            Finding three routes and pulling forecasts
          </div>
        </div>
      )}

      {result && (
        <div className={`pointer-events-none absolute top-3 right-3 z-10 ${!isDesktop && panelOpen ? 'hidden' : ''}`}>
          <MapControls
            key={isDesktop ? 'desktop' : 'mobile'}
            settings={heatmap}
            onChange={setHeatmap}
            loadLbs={result.query.load_weight_lbs}
            defaultExpanded={isDesktop}
          />
        </div>
      )}

      {result && (
        <div
          className={`pointer-events-none absolute right-3 bottom-3 z-10 transition-[left] duration-300 ${!isDesktop && panelOpen ? 'hidden' : ''}`}
          style={{ left: panelWidth + 12 }}
        >
          <div className="mx-auto max-w-[860px] pr-12 lg:pr-14">
            <TimelineBar
              store={hourStore}
              departureIso={result.query.departure_time}
              tripHours={selectedRoute ? selectedRoute.duration_seconds / 3600 : null}
            />
          </div>
        </div>
      )}
    </div>
  )
}
