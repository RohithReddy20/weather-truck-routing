export type RiskKey = 'low' | 'moderate' | 'high' | 'severe' | 'no_travel'
export type DominantFactor = 'wind' | 'rain' | 'snow' | 'none'
export type IntervalMiles = 10 | 25 | 50
export type LngLat = [number, number]

export interface Place {
  label: string
  lat: number
  lon: number
}

export interface GeocodeResult extends Place {
  city: string
  state: string
  country: string
}

export interface AnalyzeRequest {
  origin: Place | string
  destination: Place | string
  departure_time: string
  load_weight_lbs: number
  interval_miles: IntervalMiles
}

export type RiskMiles = Record<RiskKey, number>

export interface Checkpoint {
  index: number
  mile_marker: number
  segment_miles: number
  segment_start_mile: number
  segment_end_mile: number
  lat: number
  lon: number
  eta_utc: string
  offset_seconds: number
  wind_mph: number
  wind_gusts_mph: number
  rain_in_hr: number
  snow_in_hr: number
  temp_f: number
  weather_code: number
  risk_level: RiskKey
  risk_label: string
  risk_score: number
  wind_risk: RiskKey
  wind_base_risk: RiskKey
  rain_risk: RiskKey
  snow_risk: RiskKey
  load_escalated: boolean
  dominant_factor: DominantFactor
  reasons: string[]
}

export interface LineStringGeometry {
  type: 'LineString'
  coordinates: LngLat[]
}

export interface RiskSegmentFeature {
  type: 'Feature'
  properties: {
    route_id: string
    checkpoint_index: number
    risk_level: RiskKey
    risk_score: number
    start_mile: number
    end_mile: number
  }
  geometry: LineStringGeometry
}

export interface RouteResult {
  id: string
  label: string
  name: string
  source: 'osrm' | 'via'
  rank: number
  is_recommended: boolean
  distance_miles: number
  duration_seconds: number
  departure_utc: string
  eta_utc: string
  max_risk: RiskKey
  max_risk_score: number
  average_risk: number
  risk_miles: RiskMiles
  load_escalated_checkpoints: number
  geometry: LineStringGeometry
  risk_segments: { type: 'FeatureCollection'; features: RiskSegmentFeature[] }
  checkpoints: Checkpoint[]
}

export interface Heatmap {
  bounds: [number, number, number, number]
  rows: number
  cols: number
  start_time: string
  hours: number[]
  wind: number[][]
  rain: number[][]
  snow: number[][]
  corridor_mask: number[]
  units: { wind: string; rain: string; snow: string }
}

export interface AnalyzeResponse {
  query: {
    origin: Place
    destination: Place
    departure_time: string
    load_weight_lbs: number
    interval_miles: IntervalMiles
  }
  recommended_route_id: string
  recommendation_reason: string
  decided_by: string
  no_travel_advisory: boolean
  advisory_message: string | null
  routes: RouteResult[]
  heatmap: Heatmap
  generated_at: string
}

export interface ApiErrorBody {
  error: string
  field?: string
}
