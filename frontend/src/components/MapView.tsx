import type { FeatureCollection } from 'geojson'
import maplibregl, { type CanvasSource, type GeoJSONSource, type MapLayerMouseEvent } from 'maplibre-gl'
import { useEffect, useRef, useState } from 'react'
import type { AnalyzeResponse, Checkpoint, RouteResult } from '../types/api'
import { escapeHtml, formatDateTime, formatMiles } from '../utils/format'
import { HeatmapRenderer, canvasCoordinates } from '../utils/heatmap'
import type { HourStore } from '../utils/hourStore'
import { RISK_COLOR, RISK_LABEL } from '../utils/risk'
import { boundsOf, buildTrack, positionAtOffset, type RouteTrack } from '../utils/route'
import { describeWeather } from '../utils/weatherCodes'
import type { HeatmapSettings } from './MapControls'

const STYLE_PRIMARY = 'https://basemaps.cartocdn.com/gl/positron-gl-style/style.json'
const STYLE_FALLBACK = 'https://tiles.openfreemap.org/styles/positron'

export interface CheckpointFocus {
  routeId: string
  index: number
  fly: boolean
  nonce: number
}

interface Props {
  result: AnalyzeResponse | null
  selectedRouteId: string | null
  onSelectRoute: (id: string) => void
  focus: CheckpointFocus | null
  onCheckpointSelect: (index: number) => void
  heatmap: HeatmapSettings
  hourStore: HourStore
  padding: { left: number; right: number; top: number; bottom: number }
}

const RISK_MATCH = [
  'match',
  ['get', 'risk_level'],
  'low',
  RISK_COLOR.low,
  'moderate',
  RISK_COLOR.moderate,
  'high',
  RISK_COLOR.high,
  'severe',
  RISK_COLOR.severe,
  'no_travel',
  RISK_COLOR.no_travel,
  '#64748b',
] as unknown as maplibregl.ExpressionSpecification

const EMPTY: FeatureCollection = { type: 'FeatureCollection', features: [] }

async function resolveStyle(): Promise<string> {
  try {
    const controller = new AbortController()
    const timer = window.setTimeout(() => controller.abort(), 4000)
    const res = await fetch(STYLE_PRIMARY, { signal: controller.signal })
    window.clearTimeout(timer)
    if (res.ok) return STYLE_PRIMARY
  } catch {
    /* fall through to the fallback basemap */
  }
  return STYLE_FALLBACK
}

function markerEl(className: string, html: string): HTMLDivElement {
  const el = document.createElement('div')
  el.className = className
  el.innerHTML = html
  return el
}

const TRUCK_SVG =
  '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2"/><path d="M15 18H9"/><path d="M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.62l-3.48-4.35A1 1 0 0 0 17.52 8H14"/><circle cx="17" cy="18" r="2"/><circle cx="7" cy="18" r="2"/></svg>'

function popupHtml(cp: Checkpoint, route: RouteResult): string {
  const color = RISK_COLOR[cp.risk_level]
  const row = (label: string, value: string, strong = false) =>
    `<div style="display:flex;justify-content:space-between;gap:16px;padding:2px 0"><span style="color:#77828e">${label}</span><span style="font-weight:${strong ? 800 : 600};font-variant-numeric:tabular-nums">${value}</span></div>`
  const reasons = cp.reasons.map((r) => `<li style="margin:2px 0">${escapeHtml(r)}</li>`).join('')
  return `
  <div style="width:270px;font-size:12.5px;color:#16202b">
    <div style="padding:10px 12px;border-bottom:1px solid #e1e6eb;border-left:4px solid ${color};border-radius:10px 10px 0 0">
      <div style="display:flex;align-items:center;gap:8px;font-weight:800;font-size:14px">
        Mile ${formatMiles(cp.mile_marker, 1)}
        <span style="margin-left:auto;margin-right:18px;padding:1px 8px;border-radius:999px;font-size:11.5px;color:#fff;background:${color}">${RISK_LABEL[cp.risk_level]}</span>
      </div>
      <div style="color:#47525f;margin-top:2px">${escapeHtml(route.label)} ETA ${escapeHtml(formatDateTime(cp.eta_utc))}</div>
    </div>
    <div style="padding:8px 12px">
      ${row('Wind / gusts', `${cp.wind_mph.toFixed(1)} / ${cp.wind_gusts_mph.toFixed(0)} mph`, cp.wind_risk !== 'low')}
      ${row('Rain', `${cp.rain_in_hr.toFixed(2)} in/hr`, cp.rain_risk !== 'low')}
      ${row('Snow', `${cp.snow_in_hr.toFixed(2)} in/hr`, cp.snow_risk !== 'low')}
      ${row('Temperature', `${cp.temp_f.toFixed(0)}°F`)}
      ${row('Conditions', escapeHtml(describeWeather(cp.weather_code)))}
      ${cp.load_escalated ? `<div style="margin-top:6px;padding:4px 6px;border-radius:6px;background:#fff7ed;color:#9a3412;font-weight:700">Load weight escalated wind risk</div>` : ''}
      <ul style="margin:8px 0 0;padding-left:16px;color:#47525f;line-height:1.35">${reasons}</ul>
    </div>
  </div>`
}

/** Shrink padding on small viewports so fitBounds always has room to fit. */
function fitPadding(map: maplibregl.Map, p: Props['padding']): Props['padding'] {
  const { clientWidth: w, clientHeight: h } = map.getContainer()
  const kx = Math.min(1, (w * 0.7) / Math.max(1, p.left + p.right))
  const ky = Math.min(1, (h * 0.7) / Math.max(1, p.top + p.bottom))
  return { left: p.left * kx, right: p.right * kx, top: p.top * ky, bottom: p.bottom * ky }
}

export function MapView({ result, selectedRouteId, onSelectRoute, focus, onCheckpointSelect, heatmap, hourStore, padding }: Props) {
  const containerRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<maplibregl.Map | null>(null)
  const [ready, setReady] = useState(false)
  const firstSymbolRef = useRef<string | undefined>(undefined)

  const rendererRef = useRef<HeatmapRenderer | null>(null)
  const tracksRef = useRef<Map<string, RouteTrack>>(new Map())
  const selectedRef = useRef<RouteResult | null>(null)
  const heatmapRef = useRef(heatmap)
  const loadRef = useRef(0)
  const markersRef = useRef<{ a?: maplibregl.Marker; b?: maplibregl.Marker; truck?: maplibregl.Marker; pulses: maplibregl.Marker[] }>({
    pulses: [],
  })
  const hoverPopup = useRef<maplibregl.Popup | null>(null)
  const pinnedPopup = useRef<maplibregl.Popup | null>(null)
  const callbacks = useRef({ onSelectRoute, onCheckpointSelect })
  callbacks.current = { onSelectRoute, onCheckpointSelect }
  heatmapRef.current = heatmap

  // ------------------------------------------------------------------ init
  useEffect(() => {
    let cancelled = false
    let map: maplibregl.Map | null = null
    resolveStyle().then((style) => {
      if (cancelled || !containerRef.current) return
      map = new maplibregl.Map({
        container: containerRef.current,
        style,
        center: [-90, 39.5],
        zoom: 3.6,
        attributionControl: { compact: true },
        fadeDuration: 0,
      })
      mapRef.current = map
      if (import.meta.env.DEV) (window as unknown as { __map?: maplibregl.Map }).__map = map
      map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right')
      map.on('load', () => {
        if (!map) return
        const m = map
        firstSymbolRef.current = m.getStyle().layers.find((l) => l.type === 'symbol')?.id
        const before = firstSymbolRef.current
        m.addSource('routes', { type: 'geojson', data: EMPTY })
        m.addSource('risk-segments', { type: 'geojson', data: EMPTY })
        m.addSource('checkpoints', { type: 'geojson', data: EMPTY })
        const lineLayout = { 'line-join': 'round', 'line-cap': 'round' } as const
        const alt = ['!=', ['get', 'selected'], true] as maplibregl.FilterSpecification
        const sel = ['==', ['get', 'selected'], true] as maplibregl.FilterSpecification
        m.addLayer(
          {
            id: 'routes-alt-casing',
            type: 'line',
            source: 'routes',
            filter: alt,
            layout: lineLayout,
            paint: { 'line-color': '#ffffff', 'line-width': ['interpolate', ['linear'], ['zoom'], 4, 6, 10, 11] },
          },
          before,
        )
        m.addLayer(
          {
            id: 'routes-alt',
            type: 'line',
            source: 'routes',
            filter: alt,
            layout: lineLayout,
            paint: { 'line-color': '#8593a3', 'line-width': ['interpolate', ['linear'], ['zoom'], 4, 3, 10, 6] },
          },
          before,
        )
        m.addLayer(
          {
            id: 'route-sel-casing',
            type: 'line',
            source: 'routes',
            filter: sel,
            layout: lineLayout,
            paint: { 'line-color': '#16202b', 'line-width': ['interpolate', ['linear'], ['zoom'], 4, 8.5, 10, 15] },
          },
          before,
        )
        m.addLayer(
          {
            id: 'route-sel-risk',
            type: 'line',
            source: 'risk-segments',
            layout: lineLayout,
            paint: { 'line-color': RISK_MATCH, 'line-width': ['interpolate', ['linear'], ['zoom'], 4, 4.5, 10, 9] },
          },
          before,
        )
        m.addLayer({
          id: 'checkpoints',
          type: 'circle',
          source: 'checkpoints',
          paint: {
            'circle-color': RISK_MATCH,
            'circle-radius': [
              'interpolate',
              ['linear'],
              ['zoom'],
              4,
              ['case', ['>=', ['get', 'risk_score'], 3], 5.5, 4],
              10,
              ['case', ['>=', ['get', 'risk_score'], 3], 9, 7],
            ],
            'circle-stroke-color': '#ffffff',
            'circle-stroke-width': 2,
          },
        })
        m.addLayer({
          id: 'checkpoint-active',
          type: 'circle',
          source: 'checkpoints',
          filter: ['==', ['get', 'index'], -1],
          paint: { 'circle-radius': 11, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': '#16202b', 'circle-stroke-width': 3 },
        })

        m.on('mouseenter', 'routes-alt', () => (m.getCanvas().style.cursor = 'pointer'))
        m.on('mouseleave', 'routes-alt', () => (m.getCanvas().style.cursor = ''))
        m.on('click', 'routes-alt', (e: MapLayerMouseEvent) => {
          if (m.queryRenderedFeatures(e.point, { layers: ['checkpoints'] }).length) return
          const id = e.features?.[0]?.properties?.id
          if (typeof id === 'string') callbacks.current.onSelectRoute(id)
        })
        m.on('mousemove', 'checkpoints', (e: MapLayerMouseEvent) => {
          m.getCanvas().style.cursor = 'pointer'
          const idx = Number(e.features?.[0]?.properties?.index)
          const route = selectedRef.current
          const cp = route?.checkpoints[idx]
          if (!route || !cp || pinnedPopup.current?.isOpen()) return
          hoverPopup.current ??= new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 12, maxWidth: '300px' })
          hoverPopup.current.setLngLat([cp.lon, cp.lat]).setHTML(popupHtml(cp, route)).addTo(m)
        })
        m.on('mouseleave', 'checkpoints', () => {
          m.getCanvas().style.cursor = ''
          hoverPopup.current?.remove()
        })
        m.on('click', 'checkpoints', (e: MapLayerMouseEvent) => {
          const idx = Number(e.features?.[0]?.properties?.index)
          if (Number.isFinite(idx)) callbacks.current.onCheckpointSelect(idx)
        })
        m.on('moveend', () => pushHeatmapTexture())
        setReady(true)
      })
    })
    return () => {
      cancelled = true
      map?.remove()
      mapRef.current = null
      setReady(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // ------------------------------------------------------------------ heatmap plumbing
  function pushHeatmapTexture() {
    const map = mapRef.current
    const src = map?.getSource('heatmap') as CanvasSource | undefined
    if (!map || !src) return
    // pause() re-runs prepare() while _playing is true, which uploads the canvas
    // to the WebGL texture immediately; triggerRepaint() then draws it.
    src.play()
    src.pause()
    map.triggerRepaint()
  }

  function drawFrame(hour: number) {
    const map = mapRef.current
    const renderer = rendererRef.current
    const settings = heatmapRef.current
    if (map && renderer && settings.visible) {
      renderer.draw(hour, settings.layer, loadRef.current)
      pushHeatmapTexture()
    }
    const truck = markersRef.current.truck
    const route = selectedRef.current
    const track = route ? tracksRef.current.get(route.id) : undefined
    if (truck) {
      const at = track ? positionAtOffset(track, hour * 3600) : null
      const el = truck.getElement()
      if (at) {
        truck.setLngLat(at.position)
        el.style.visibility = 'visible'
        el.title = `Truck at mile ${formatMiles(at.mile, 0)}`
      } else {
        el.style.visibility = 'hidden'
      }
    }
  }

  // Coalesce scrubber updates to one draw per animation frame.
  useEffect(() => {
    let rafId: number | null = null
    const unsubscribe = hourStore.subscribe(() => {
      if (rafId != null) return
      rafId = requestAnimationFrame(() => {
        rafId = null
        drawFrame(hourStore.get())
      })
    })
    return () => {
      unsubscribe()
      if (rafId != null) cancelAnimationFrame(rafId)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hourStore])

  // ------------------------------------------------------------------ result -> sources, heatmap, markers
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    if (map.getLayer('heatmap-layer')) map.removeLayer('heatmap-layer')
    if (map.getSource('heatmap')) map.removeSource('heatmap')
    rendererRef.current = null
    markersRef.current.a?.remove()
    markersRef.current.b?.remove()
    markersRef.current.truck?.remove()
    markersRef.current = { pulses: markersRef.current.pulses }
    tracksRef.current = new Map()
    pinnedPopup.current?.remove()
    hoverPopup.current?.remove()
    if (!result) return

    loadRef.current = result.query.load_weight_lbs
    for (const r of result.routes) tracksRef.current.set(r.id, buildTrack(r))

    const renderer = new HeatmapRenderer(result.heatmap)
    rendererRef.current = renderer
    if (import.meta.env.DEV) (window as unknown as { __heatmap?: HeatmapRenderer }).__heatmap = renderer
    renderer.draw(hourStore.get(), heatmapRef.current.layer, loadRef.current)
    map.addSource('heatmap', {
      type: 'canvas',
      canvas: renderer.canvas,
      coordinates: canvasCoordinates(result.heatmap.bounds),
      animate: false,
    })
    map.addLayer(
      {
        id: 'heatmap-layer',
        type: 'raster',
        source: 'heatmap',
        layout: { visibility: heatmapRef.current.visible ? 'visible' : 'none' },
        paint: { 'raster-opacity': heatmapRef.current.opacity, 'raster-fade-duration': 0, 'raster-resampling': 'linear' },
      },
      'routes-alt-casing',
    )

    const { origin, destination } = result.query
    markersRef.current.a = new maplibregl.Marker({ element: markerEl('wtr-pin', '<span>A</span>') })
      .setLngLat([origin.lon, origin.lat])
      .addTo(map)
    markersRef.current.b = new maplibregl.Marker({ element: markerEl('wtr-pin wtr-pin-b', '<span>B</span>') })
      .setLngLat([destination.lon, destination.lat])
      .addTo(map)
    markersRef.current.truck = new maplibregl.Marker({ element: markerEl('wtr-truck', TRUCK_SVG) })
      .setLngLat([origin.lon, origin.lat])
      .addTo(map)

    const [sw, ne] = boundsOf(result.routes)
    map.setPadding({ top: 0, right: 0, bottom: 0, left: 0 })
    map.fitBounds([sw, ne], { padding: fitPadding(map, padding), duration: 900, maxZoom: 9 })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result, ready])

  // ------------------------------------------------------------------ selection -> route styling + checkpoints
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    const routes = result?.routes ?? []
    const selected = routes.find((r) => r.id === selectedRouteId) ?? routes[0] ?? null
    selectedRef.current = selected
    ;(map.getSource('routes') as GeoJSONSource).setData({
      type: 'FeatureCollection',
      features: [...routes]
        .sort((a, b) => (a.id === selected?.id ? 1 : 0) - (b.id === selected?.id ? 1 : 0))
        .map((r) => ({ type: 'Feature', properties: { id: r.id, selected: r.id === selected?.id }, geometry: r.geometry })),
    })
    ;(map.getSource('risk-segments') as GeoJSONSource).setData((selected?.risk_segments as FeatureCollection | undefined) ?? EMPTY)
    ;(map.getSource('checkpoints') as GeoJSONSource).setData({
      type: 'FeatureCollection',
      features: (selected?.checkpoints ?? []).map((cp) => ({
        type: 'Feature',
        properties: { index: cp.index, risk_level: cp.risk_level, risk_score: cp.risk_score },
        geometry: { type: 'Point', coordinates: [cp.lon, cp.lat] },
      })),
    })

    markersRef.current.pulses.forEach((m) => m.remove())
    markersRef.current.pulses = (selected?.checkpoints ?? [])
      .filter((cp) => cp.risk_score >= 3)
      .slice(0, 80)
      .map((cp) => {
        const el = markerEl('wtr-pulse', '')
        el.style.setProperty('--c', RISK_COLOR[cp.risk_level])
        el.setAttribute('aria-hidden', 'true')
        return new maplibregl.Marker({ element: el }).setLngLat([cp.lon, cp.lat]).addTo(map)
      })
    pinnedPopup.current?.remove()
    hoverPopup.current?.remove()
    map.setFilter('checkpoint-active', ['==', ['get', 'index'], -1])
    drawFrame(hourStore.get())
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result, selectedRouteId, ready])

  // ------------------------------------------------------------------ heatmap settings
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map || !map.getLayer('heatmap-layer')) return
    map.setLayoutProperty('heatmap-layer', 'visibility', heatmap.visible ? 'visible' : 'none')
    map.setPaintProperty('heatmap-layer', 'raster-opacity', heatmap.opacity)
    drawFrame(hourStore.get())
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [heatmap.layer, heatmap.visible, heatmap.opacity, ready, result])

  // ------------------------------------------------------------------ checkpoint focus (timeline click or map click)
  useEffect(() => {
    const map = mapRef.current
    const route = selectedRef.current
    if (!ready || !map || !focus || !route || route.id !== focus.routeId) return
    const cp = route.checkpoints[focus.index]
    if (!cp) return
    map.setFilter('checkpoint-active', ['==', ['get', 'index'], cp.index])
    hoverPopup.current?.remove()
    pinnedPopup.current?.remove()
    pinnedPopup.current = new maplibregl.Popup({ offset: 14, maxWidth: '300px', closeOnClick: true })
      .setLngLat([cp.lon, cp.lat])
      .setHTML(popupHtml(cp, route))
      .addTo(map)
    if (focus.fly) {
      // `offset` (not `padding`): flyTo's padding would persist on the map and break later fitBounds calls.
      const offset: [number, number] = [(padding.left - padding.right) / 2, (padding.top - padding.bottom) / 2]
      map.flyTo({ center: [cp.lon, cp.lat], zoom: Math.max(map.getZoom(), 7), offset, speed: 1.6 })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focus, ready])

  // MapLibre's stylesheet forces `position: relative` on its container, so the
  // absolutely positioned wrapper owns the full-viewport box.
  return (
    <div className="absolute inset-0" role="region" aria-label="Route map">
      <div ref={containerRef} className="h-full w-full" />
    </div>
  )
}
