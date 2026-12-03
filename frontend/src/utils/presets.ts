import type { Place } from '../types/api'

export interface CorridorPreset {
  id: string
  origin: Place
  destination: Place
}

export const PRESETS: CorridorPreset[] = [
  {
    id: 'chi-nyc',
    origin: { label: 'Chicago, IL', lat: 41.8781, lon: -87.6298 },
    destination: { label: 'New York, NY', lat: 40.7128, lon: -74.006 },
  },
  {
    id: 'den-slc',
    origin: { label: 'Denver, CO', lat: 39.7392, lon: -104.9903 },
    destination: { label: 'Salt Lake City, UT', lat: 40.7608, lon: -111.891 },
  },
  {
    id: 'sea-msp',
    origin: { label: 'Seattle, WA', lat: 47.6062, lon: -122.3321 },
    destination: { label: 'Minneapolis, MN', lat: 44.9778, lon: -93.265 },
  },
  {
    id: 'dal-atl',
    origin: { label: 'Dallas, TX', lat: 32.7767, lon: -96.797 },
    destination: { label: 'Atlanta, GA', lat: 33.749, lon: -84.388 },
  },
]

export function shortCity(label: string): string {
  return label.split(',')[0]
}
