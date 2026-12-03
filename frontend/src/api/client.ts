import type { AnalyzeRequest, AnalyzeResponse, ApiErrorBody, GeocodeResult } from '../types/api'

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '')

export class ApiError extends Error {
  readonly status: number
  readonly field?: string

  constructor(message: string, status: number, field?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.field = field
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { Accept: 'application/json', ...(init?.body ? { 'Content-Type': 'application/json' } : {}) },
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError('Cannot reach the routing server. Check that the backend is running.', 0)
  }
  const text = await response.text()
  let body: unknown = null
  try {
    body = text ? JSON.parse(text) : null
  } catch {
    body = null
  }
  if (!response.ok) {
    const err = body as ApiErrorBody | null
    throw new ApiError(err?.error ?? `Request failed with HTTP ${response.status}`, response.status, err?.field)
  }
  return body as T
}

export function geocode(query: string, signal?: AbortSignal): Promise<GeocodeResult[]> {
  return request<{ results: GeocodeResult[] }>(`/api/geocode/?q=${encodeURIComponent(query)}`, { signal }).then((r) => r.results)
}

export function analyzeRoutes(body: AnalyzeRequest, signal?: AbortSignal): Promise<AnalyzeResponse> {
  return request<AnalyzeResponse>('/api/routes/analyze/', { method: 'POST', body: JSON.stringify(body), signal })
}
