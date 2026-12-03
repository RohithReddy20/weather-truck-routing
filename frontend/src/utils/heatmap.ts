/**
 * Offscreen-canvas corridor heatmap renderer.
 *
 * The backend sends a coarse rows x cols grid (cell centres, row 0 = north) for
 * 49 hourly steps. Each frame we (1) interpolate the grid in time for the
 * fractional hour, then (2) bilinearly upsample it to a ~240 px canvas, apply
 * the smooth corridor mask and map values through precomputed RGBA lookup
 * tables. All per-pixel geometry (including the Web-Mercator row correction) is
 * precomputed once, so a frame costs ~1 ms and playback stays at 60 FPS.
 */
import type { Heatmap } from '../types/api'
import { RISK_RGB, classifyRain, classifySnow, windRiskWithLoad } from './risk'

export type HeatmapLayer = 'risk' | 'wind' | 'rain' | 'snow'
export type FieldLayer = Exclude<HeatmapLayer, 'risk'>

type RGBA = [number, number, number, number]

export interface Ramp {
  label: string
  unit: string
  max: number
  stops: { v: number; c: RGBA }[]
  ticks: { v: number; label: string }[]
}

export const RAMPS: Record<FieldLayer, Ramp> = {
  wind: {
    label: 'Wind speed',
    unit: 'mph',
    max: 65,
    stops: [
      { v: 0, c: [125, 211, 252, 0] },
      { v: 10, c: [56, 189, 248, 70] },
      { v: 25, c: [250, 204, 21, 140] },
      { v: 35, c: [249, 115, 22, 170] },
      { v: 45, c: [220, 38, 38, 190] },
      { v: 55, c: [162, 28, 175, 210] },
      { v: 65, c: [112, 26, 117, 220] },
    ],
    ticks: [
      { v: 0, label: '0' },
      { v: 25, label: '25' },
      { v: 35, label: '35' },
      { v: 45, label: '45' },
      { v: 55, label: '55+' },
    ],
  },
  rain: {
    label: 'Rain rate',
    unit: 'in/hr',
    max: 1.25,
    stops: [
      { v: 0, c: [134, 239, 172, 0] },
      { v: 0.02, c: [134, 239, 172, 80] },
      { v: 0.1, c: [34, 197, 94, 135] },
      { v: 0.25, c: [234, 179, 8, 165] },
      { v: 0.5, c: [249, 115, 22, 185] },
      { v: 1.0, c: [220, 38, 38, 200] },
      { v: 1.25, c: [162, 28, 175, 215] },
    ],
    ticks: [
      { v: 0, label: '0' },
      { v: 0.1, label: '.10' },
      { v: 0.25, label: '.25' },
      { v: 0.5, label: '.50' },
      { v: 1.0, label: '1.0+' },
    ],
  },
  snow: {
    label: 'Snowfall rate',
    unit: 'in/hr',
    max: 3.5,
    stops: [
      { v: 0, c: [186, 230, 253, 0] },
      { v: 0.1, c: [186, 230, 253, 90] },
      { v: 0.5, c: [56, 189, 248, 140] },
      { v: 1.0, c: [37, 99, 235, 170] },
      { v: 2.0, c: [79, 70, 229, 190] },
      { v: 3.0, c: [147, 51, 234, 210] },
      { v: 3.5, c: [162, 28, 175, 220] },
    ],
    ticks: [
      { v: 0, label: '0' },
      { v: 0.5, label: '0.5' },
      { v: 1, label: '1' },
      { v: 2, label: '2' },
      { v: 3, label: '3+' },
    ],
  },
}

/** Alpha per combined-risk class (Low stays faint so the corridor is still legible). */
const RISK_ALPHA = [46, 150, 172, 192, 210]

const LUT_SIZE = 512

function buildLut(ramp: Ramp): Uint8ClampedArray {
  const lut = new Uint8ClampedArray(LUT_SIZE * 4)
  const { stops, max } = ramp
  for (let i = 0; i < LUT_SIZE; i++) {
    const v = (i / (LUT_SIZE - 1)) * max
    let k = 0
    while (k < stops.length - 2 && v > stops[k + 1].v) k++
    const a = stops[k]
    const b = stops[k + 1]
    const t = Math.max(0, Math.min(1, (v - a.v) / (b.v - a.v)))
    for (let ch = 0; ch < 4; ch++) lut[i * 4 + ch] = a.c[ch] + (b.c[ch] - a.c[ch]) * t
  }
  return lut
}

const LUTS: Record<FieldLayer, Uint8ClampedArray> = {
  wind: buildLut(RAMPS.wind),
  rain: buildLut(RAMPS.rain),
  snow: buildLut(RAMPS.snow),
}

export function rampGradientCss(ramp: Ramp): string {
  const parts = ramp.stops.map(({ v, c }) => {
    const alpha = Math.max(0.12, c[3] / 255)
    return `rgba(${c[0]},${c[1]},${c[2]},${alpha.toFixed(2)}) ${((v / ramp.max) * 100).toFixed(1)}%`
  })
  return `linear-gradient(90deg, ${parts.join(', ')})`
}

const mercY = (lat: number) => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360))
const invMercY = (y: number) => (Math.atan(Math.sinh(y)) * 180) / Math.PI

export function canvasSizeFor(bounds: Heatmap['bounds'], maxDim = 240): { width: number; height: number } {
  const [minLon, minLat, maxLon, maxLat] = bounds
  const w = ((maxLon - minLon) * Math.PI) / 180
  const h = mercY(maxLat) - mercY(minLat)
  const aspect = w / h
  if (aspect >= 1) return { width: maxDim, height: Math.max(48, Math.round(maxDim / aspect)) }
  return { width: Math.max(48, Math.round(maxDim * aspect)), height: maxDim }
}

/** MapLibre canvas-source corner order: top-left, top-right, bottom-right, bottom-left. */
export function canvasCoordinates(bounds: Heatmap['bounds']): [[number, number], [number, number], [number, number], [number, number]] {
  const [minLon, minLat, maxLon, maxLat] = bounds
  return [
    [minLon, maxLat],
    [maxLon, maxLat],
    [maxLon, minLat],
    [minLon, minLat],
  ]
}

function axis(n: number, cells: number, toGrid: (i: number) => number) {
  const i0 = new Int32Array(n)
  const f = new Float32Array(n)
  for (let i = 0; i < n; i++) {
    const g = Math.max(0, Math.min(cells - 1, toGrid(i)))
    const base = cells > 1 ? Math.min(Math.floor(g), cells - 2) : 0
    i0[i] = base
    f[i] = cells > 1 ? g - base : 0
  }
  return { i0, f }
}

export class HeatmapRenderer {
  readonly canvas: HTMLCanvasElement
  readonly width: number
  readonly height: number
  private readonly hm: Heatmap
  private readonly ctx: CanvasRenderingContext2D
  private readonly image: ImageData
  private readonly cx0: Int32Array
  private readonly cfx: Float32Array
  private readonly ry0: Int32Array
  private readonly rfy: Float32Array
  private readonly pixMask: Float32Array
  private readonly cellWind: Float32Array
  private readonly cellRain: Float32Array
  private readonly cellSnow: Float32Array

  constructor(hm: Heatmap, maxDim = 240) {
    this.hm = hm
    const { width, height } = canvasSizeFor(hm.bounds, maxDim)
    this.width = width
    this.height = height
    this.canvas = document.createElement('canvas')
    this.canvas.width = width
    this.canvas.height = height
    const ctx = this.canvas.getContext('2d', { willReadFrequently: false })
    if (!ctx) throw new Error('2D canvas not supported')
    this.ctx = ctx
    this.image = ctx.createImageData(width, height)

    const { rows, cols, bounds } = hm
    const [, minLat, , maxLat] = bounds
    const top = mercY(maxLat)
    const bottom = mercY(minLat)
    const cAxis = axis(width, cols, (x) => ((x + 0.5) / width) * cols - 0.5)
    const rAxis = axis(height, rows, (y) => {
      const lat = invMercY(top - ((y + 0.5) / height) * (top - bottom)) // Web-Mercator row -> latitude
      return ((maxLat - lat) / (maxLat - minLat)) * rows - 0.5
    })
    this.cx0 = cAxis.i0
    this.cfx = cAxis.f
    this.ry0 = rAxis.i0
    this.rfy = rAxis.f

    const n = rows * cols
    this.cellWind = new Float32Array(n)
    this.cellRain = new Float32Array(n)
    this.cellSnow = new Float32Array(n)

    // Corridor mask, smoothstep-feathered, times an edge vignette so the overlay
    // always fades to nothing before the canvas border (no visible box).
    const mask = Float32Array.from(hm.corridor_mask)
    this.pixMask = new Float32Array(width * height)
    const edge = (i: number, n: number) => {
      const t = Math.min(1, Math.min(i + 0.5, n - i - 0.5) / (0.14 * n))
      return t * t * (3 - 2 * t)
    }
    for (let y = 0; y < height; y++) {
      const ey = edge(y, height)
      for (let x = 0; x < width; x++) {
        const m = Math.max(0, Math.min(1, this.sample(mask, x, y)))
        this.pixMask[y * width + x] = m * m * (3 - 2 * m) * ey * edge(x, width)
      }
    }
  }

  private sample(cells: Float32Array, x: number, y: number): number {
    const cols = this.hm.cols
    const c0 = this.cx0[x]
    const r0 = this.ry0[y]
    const c1 = Math.min(c0 + 1, cols - 1)
    const r1 = Math.min(r0 + 1, this.hm.rows - 1)
    const tx = this.cfx[x]
    const ty = this.rfy[y]
    const top = cells[r0 * cols + c0] * (1 - tx) + cells[r0 * cols + c1] * tx
    const bot = cells[r1 * cols + c0] * (1 - tx) + cells[r1 * cols + c1] * tx
    return top * (1 - ty) + bot * ty
  }

  private fillCells(target: Float32Array, frames: number[][], hour: number) {
    const last = frames.length - 1
    const h = Math.max(0, Math.min(last, hour))
    const h0 = Math.floor(h)
    const h1 = Math.min(last, h0 + 1)
    const t = h - h0
    const a = frames[h0]
    const b = frames[h1]
    for (let k = 0; k < target.length; k++) target[k] = a[k] + (b[k] - a[k]) * t
  }

  /** Render the corridor at a fractional forecast hour (0-48). */
  draw(hour: number, layer: HeatmapLayer, loadLbs: number): void {
    const { width, height, pixMask } = this
    const data = this.image.data
    const needWind = layer === 'risk' || layer === 'wind'
    const needRain = layer === 'risk' || layer === 'rain'
    const needSnow = layer === 'risk' || layer === 'snow'
    if (needWind) this.fillCells(this.cellWind, this.hm.wind, hour)
    if (needRain) this.fillCells(this.cellRain, this.hm.rain, hour)
    if (needSnow) this.fillCells(this.cellSnow, this.hm.snow, hour)

    const field = layer === 'risk' ? null : layer
    const lut = field ? LUTS[field] : null
    const cells = field === 'wind' ? this.cellWind : field === 'rain' ? this.cellRain : this.cellSnow
    const scale = field ? (LUT_SIZE - 1) / RAMPS[field].max : 0

    let p = 0
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++, p++) {
        const o = p * 4
        const m = pixMask[p]
        if (m < 0.004) {
          data[o + 3] = 0
          continue
        }
        if (lut) {
          const v = this.sample(cells, x, y)
          const idx = Math.min(LUT_SIZE - 1, Math.max(0, Math.round(v * scale))) * 4
          data[o] = lut[idx]
          data[o + 1] = lut[idx + 1]
          data[o + 2] = lut[idx + 2]
          data[o + 3] = lut[idx + 3] * m
        } else {
          const level = Math.max(
            windRiskWithLoad(this.sample(this.cellWind, x, y), loadLbs),
            classifyRain(this.sample(this.cellRain, x, y)),
            classifySnow(this.sample(this.cellSnow, x, y)),
          )
          const rgb = RISK_RGB[level]
          data[o] = rgb[0]
          data[o + 1] = rgb[1]
          data[o + 2] = rgb[2]
          data[o + 3] = RISK_ALPHA[level] * m
        }
      }
    }
    this.ctx.putImageData(this.image, 0, 0)
  }
}
