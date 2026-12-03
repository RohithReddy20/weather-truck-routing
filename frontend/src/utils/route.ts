import type { LngLat, RouteResult } from '../types/api'

const R_MI = 3958.7613

function haversine(a: LngLat, b: LngLat): number {
  const toRad = Math.PI / 180
  const dLat = (b[1] - a[1]) * toRad
  const dLon = (b[0] - a[0]) * toRad
  const s = Math.sin(dLat / 2) ** 2 + Math.cos(a[1] * toRad) * Math.cos(b[1] * toRad) * Math.sin(dLon / 2) ** 2
  return 2 * R_MI * Math.asin(Math.min(1, Math.sqrt(s)))
}

/** Precomputed lookup tables to place the truck along a route at any time offset. */
export interface RouteTrack {
  coords: LngLat[]
  cumMiles: Float64Array
  cpSeconds: Float64Array
  cpMiles: Float64Array
  durationSeconds: number
}

export function buildTrack(route: RouteResult): RouteTrack {
  const coords = route.geometry.coordinates
  const cum = new Float64Array(coords.length)
  for (let i = 1; i < coords.length; i++) cum[i] = cum[i - 1] + haversine(coords[i - 1], coords[i])
  const scale = cum[cum.length - 1] > 0 ? route.distance_miles / cum[cum.length - 1] : 0
  for (let i = 0; i < cum.length; i++) cum[i] *= scale
  return {
    coords,
    cumMiles: cum,
    cpSeconds: Float64Array.from(route.checkpoints.map((c) => c.offset_seconds)),
    cpMiles: Float64Array.from(route.checkpoints.map((c) => c.mile_marker)),
    durationSeconds: route.duration_seconds,
  }
}

function upperBound(arr: Float64Array, value: number): number {
  let lo = 0
  let hi = arr.length
  while (lo < hi) {
    const mid = (lo + hi) >>> 1
    if (arr[mid] <= value) lo = mid + 1
    else hi = mid
  }
  return lo
}

function interp(xs: Float64Array, ys: Float64Array, x: number): number {
  if (x <= xs[0]) return ys[0]
  if (x >= xs[xs.length - 1]) return ys[ys.length - 1]
  const i = upperBound(xs, x) - 1
  const span = xs[i + 1] - xs[i]
  const f = span > 0 ? (x - xs[i]) / span : 0
  return ys[i] + (ys[i + 1] - ys[i]) * f
}

export function positionAtMile(track: RouteTrack, mile: number): LngLat {
  const { cumMiles, coords } = track
  if (mile <= 0) return coords[0]
  if (mile >= cumMiles[cumMiles.length - 1]) return coords[coords.length - 1]
  const i = upperBound(cumMiles, mile) - 1
  const span = cumMiles[i + 1] - cumMiles[i]
  const f = span > 0 ? (mile - cumMiles[i]) / span : 0
  const a = coords[i]
  const b = coords[i + 1]
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f]
}

/** Truck position `seconds` after departure, or null outside the trip window. */
export function positionAtOffset(track: RouteTrack, seconds: number): { position: LngLat; mile: number } | null {
  if (seconds < 0 || seconds > track.durationSeconds) return null
  const mile = interp(track.cpSeconds, track.cpMiles, seconds)
  return { position: positionAtMile(track, mile), mile }
}

export function boundsOf(routes: RouteResult[]): [LngLat, LngLat] {
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (const r of routes) {
    for (const [x, y] of r.geometry.coordinates) {
      if (x < minX) minX = x
      if (y < minY) minY = y
      if (x > maxX) maxX = x
      if (y > maxY) maxY = y
    }
  }
  return [
    [minX, minY],
    [maxX, maxY],
  ]
}
