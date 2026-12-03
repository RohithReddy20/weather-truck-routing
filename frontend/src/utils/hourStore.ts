/**
 * Tiny external store for the forecast-hour scrubber. The map heatmap and truck
 * marker subscribe imperatively, so 60 FPS playback never re-renders React trees
 * other than the small timeline readout.
 */
type Listener = (hour: number) => void

export interface HourStore {
  get: () => number
  set: (hour: number) => void
  subscribe: (listener: Listener) => () => void
}

export const MAX_HOUR = 48

export function createHourStore(initial = 0): HourStore {
  let hour = initial
  const listeners = new Set<Listener>()
  return {
    get: () => hour,
    set: (next) => {
      const clamped = Math.max(0, Math.min(MAX_HOUR, next))
      if (clamped === hour) return
      hour = clamped
      listeners.forEach((l) => l(hour))
    },
    subscribe: (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
  }
}
