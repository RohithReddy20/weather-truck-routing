/**
 * Client-side mirror of backend/routing/risk.py. Used for the heatmap "Risk"
 * layer and UI badges; the backend remains the source of truth for routes.
 */
import type { RiskKey } from '../types/api'

export const RISK_KEYS: readonly RiskKey[] = ['low', 'moderate', 'high', 'severe', 'no_travel']

export const RISK_LABEL: Record<RiskKey, string> = {
  low: 'Low',
  moderate: 'Moderate',
  high: 'High',
  severe: 'Severe',
  no_travel: 'No Travel',
}

/** Emerald / amber / orange / red / magenta-purple. */
export const RISK_COLOR: Record<RiskKey, string> = {
  low: '#10B981',
  moderate: '#F59E0B',
  high: '#F97316',
  severe: '#DC2626',
  no_travel: '#A21CAF',
}

export const RISK_RGB: readonly [number, number, number][] = [
  [16, 185, 129],
  [245, 158, 11],
  [249, 115, 22],
  [220, 38, 38],
  [162, 28, 175],
]

export const HEAVY_LOAD_NO_TRAVEL_LBS = 30_000
export const HEAVY_LOAD_SEVERE_LBS = 40_000

export function classifyWind(mph: number): number {
  if (mph < 25) return 0
  if (mph < 35) return 1
  if (mph < 45) return 2
  if (mph < 55) return 3
  return 4
}

export function classifyRain(inHr: number): number {
  if (inHr < 0.1) return 0
  if (inHr <= 0.25) return 1
  if (inHr <= 0.5) return 2
  if (inHr <= 1.0) return 3
  return 4
}

export function classifySnow(inHr: number): number {
  if (inHr < 0.5) return 0
  if (inHr <= 1.0) return 1
  if (inHr <= 2.0) return 2
  if (inHr <= 3.0) return 3
  return 4
}

export function windRiskWithLoad(mph: number, loadLbs: number): number {
  const base = classifyWind(mph)
  if (base === 3 && loadLbs > HEAVY_LOAD_NO_TRAVEL_LBS) return 4
  if (base === 2 && loadLbs > HEAVY_LOAD_SEVERE_LBS) return 3
  return base
}

export function combinedRisk(windMph: number, rainInHr: number, snowInHr: number, loadLbs: number): number {
  return Math.max(windRiskWithLoad(windMph, loadLbs), classifyRain(rainInHr), classifySnow(snowInHr))
}

export function riskKeyFromScore(score: number): RiskKey {
  return RISK_KEYS[Math.max(0, Math.min(4, Math.round(score)))]
}
