# Weather-Aware Truck Routing

Helps commercial truck drivers and dispatchers pick the safest, fastest route. For three genuinely
distinct drivable routes it samples checkpoints along the road, forecasts the weather **at each
checkpoint's ETA**, applies wind/rain/snow thresholds with load-weight escalation, weights each
checkpoint by the miles it represents, and ranks the routes with a strict, explainable sort.
A 0–48 h corridor weather heatmap scrubs and plays back at 60 FPS without extra API calls.

**Live app:** https://weather-truck-routing-six.vercel.app (Vercel, frontend and API on one domain; API health at
[`/api/health/`](https://weather-truck-routing-six.vercel.app/api/health/)).

```
backend/   Django 5.2 + DRF API (Python 3.12)        frontend/   React 19 + TypeScript + Vite + Tailwind 4 + MapLibre GL
```

## Architecture

```
React SPA ──/api──▶ Django REST ──▶ services.analyze()
                                     ├─ clients/geocoding.py  Photon → Nominatim fallback (15 min TTL cache)
                                     ├─ clients/osrm.py        OSRM alternatives + perpendicular via-points → 3 distinct routes (30 min cache)
                                     ├─ geometry.py            checkpoints, exact ETAs, corridor grid + mask, Douglas-Peucker, overlap
                                     ├─ clients/weather.py     Open-Meteo, 45 coords/request, 4 workers, 10 min cache @ 0.05°
                                     └─ risk.py                pure rules: classification, load escalation, risk miles, ranking
```

| Module | Responsibility |
| --- | --- |
| `routing/risk.py` | Pure, deterministic domain logic: thresholds, load escalation, combined risk + reasons, Voronoi risk miles, ranking and recommendation text. |
| `routing/geometry.py` | Pure geodesic helpers: haversine, checkpoint sampling, ETA interpolation from OSRM annotations (distance-ratio fallback), corridor bbox/grid/mask, DP simplification, route overlap and backtrack detection, perpendicular via-points. |
| `routing/clients/*` | Upstream I/O only: User-Agent, timeouts, retries on 429/5xx, TTL caches. |
| `routing/services.py` | Orchestrator; builds the JSON response. |
| `frontend/src/utils/heatmap.ts` | Offscreen-canvas heatmap renderer (bilinear, Web-Mercator row correction, LUT colouring). |
| `frontend/src/utils/risk.ts` | Client mirror of the backend rules (used by the heatmap "Risk" layer). |

### Request pipeline (`POST /api/routes/analyze/`)

1. Validate input (interval ∈ {10, 25, 50}; load 0–80,000 lb; departure within −2 / +13 days). Geocode string locations.
2. OSRM `route/v1/driving/{o};{d}?alternatives=3&overview=full&geometries=geojson&steps=true&annotations=duration,distance`.
   The public demo often returns only 1–2 routes, so when fewer than 3 survive the app routes `origin;via;destination`
   through via-points offset perpendicular to the O–D chord (±12/20/30 % at the midpoint, then ±15/25 % at ⅓ and ⅔,
   then ±40/50 %) in parallel (`ThreadPoolExecutor`). Candidates are rejected when they are more than 1.65× the shortest
   distance, retrace themselves (U-turn spurs or loops at the via-point), or share more than 85 % of their corridor with
   a route already chosen. A final pass relaxes similarity to 93 % only if still short of three.
3. Route names come from the two longest numbered highways in OSRM `steps` (`via I-80 E / I-90 E`; Interstate cardinal
   direction from number parity plus net displacement). Name collisions are broken with the most route-specific road.
4. Checkpoints at mile 0, every interval, and the exact destination mileage, positioned on the **full** OSRM geometry.
   ETAs come from cumulative `legs[].annotation.duration` (rescaled to the route total), with a distance-ratio fallback.
5. Display geometry is simplified afterwards with Douglas-Peucker to ~900 vertices (500–1200), and risk-coloured
   `risk_segments` are cut from it per checkpoint mileage interval.
6. One concurrent Open-Meteo pass covers every checkpoint plus the corridor grid (coordinates snapped to 0.05°, which is
   at or below model resolution, deduplicated and cached for 10 minutes).
7. Weather is linearly interpolated to each checkpoint's exact ETA (nearest hour for `weather_code`), rounded to the
   precision shown to users, **then** classified, so displayed values are exactly what the rules saw.

## Exact risk rules

| Level (score) | Wind `wind_mph` | Rain `rain_in_hr` | Snow `snow_in_hr` |
| --- | --- | --- | --- |
| Low (0) | `w < 25` | `r < 0.10` | `s < 0.5` |
| Moderate (1) | `25 ≤ w < 35` | `0.10 ≤ r ≤ 0.25` | `0.5 ≤ s ≤ 1.0` |
| High (2) | `35 ≤ w < 45` | `0.25 < r ≤ 0.50` | `1.0 < s ≤ 2.0` |
| Severe (3) | `45 ≤ w < 55` | `0.50 < r ≤ 1.00` | `2.0 < s ≤ 3.0` |
| No Travel (4) | `w ≥ 55` | `r > 1.00` | `s > 3.0` |

Wind uses half-open bands so 34.7 or 44.9 mph never fall in a gap. Wind is the 10 m sustained wind speed (gusts are
reported but not scored).

**Load escalation** (strictly greater than):

- `w ≥ 55` → No Travel at any weight (base rule, not counted as an escalation).
- `45 ≤ w < 55` and `load > 30,000 lb` → No Travel. Exactly 30,000 lb does not escalate.
- `35 ≤ w < 45` and `load > 40,000 lb` → Severe. Exactly 40,000 lb does not escalate.

**Checkpoint risk** = `max(wind_after_load, rain, snow)`, with `load_escalated`, `dominant_factor`
(`wind | rain | snow | none`; ties resolve in that order) and human-readable `reasons`.

**Risk miles.** Each checkpoint owns its Voronoi interval along the route: the first `[0, (d0+d1)/2]`, interior
`[(d(i-1)+d(i))/2, (d(i)+d(i+1))/2]`, the last `[(d(n-2)+d(n-1))/2, total]`. Miles are summed per level and rounded to
0.01 mi with largest-remainder apportionment, so `risk_miles` always sums exactly to `distance_miles`.
`average_risk = Σ(weight × score) / total_miles` (0.00–4.00).

**Ranking** (lexicographic; miles compared at the displayed 0.01 mi, average risk at 0.01):

1. fewest No Travel miles, 2. fewest Severe miles, 3. fewest High miles, 4. lowest average risk, 5. shortest duration.

Rank 1 is `is_recommended`. `recommendation_reason` names the tier that separated the winner from the runner-up, e.g.
`Tied on No Travel miles; Route B (via I-80 E / I-76 E) has the fewest Severe miles: 0 Severe miles vs 42.5 Severe miles on Route A (...)`
or `Tied on Low risk; Route A (...) has the fastest travel time by 44 min vs Route B (...)`.
If every route has No Travel miles, `no_travel_advisory` is true and `advisory_message` advises delaying departure while
naming the least hazardous route.

## API

`GET /api/health/` → `{"status": "ok"}`

`GET /api/geocode/?q=Chicago` → `{"results": [{"label": "Chicago, IL", "city", "state", "country", "lat", "lon"}]}`

`POST /api/routes/analyze/`

```json
{
  "origin": { "lat": 41.8781, "lon": -87.6298, "label": "Chicago, IL" },
  "destination": "New York, NY",
  "departure_time": "2026-12-04T08:00:00Z",
  "load_weight_lbs": 42000,
  "interval_miles": 25
}
```

`origin`/`destination` accept `{lat, lon, label?}`, `{label}` or a plain string (geocoded server-side).
`departure_time` is optional (defaults to now).

Response (abridged):

```jsonc
{
  "query": { "origin": {...}, "destination": {...}, "departure_time": "...Z", "load_weight_lbs": 42000, "interval_miles": 25 },
  "recommended_route_id": "route-a",
  "recommendation_reason": "…",
  "decided_by": "no_travel | severe | high | average_risk | duration | tie | only_route",
  "no_travel_advisory": false,
  "advisory_message": null,
  "routes": [{
    "id": "route-a", "label": "Route A", "name": "via I-80 E / I-90 E", "source": "osrm | via",
    "rank": 1, "is_recommended": true,
    "distance_miles": 790.4, "duration_seconds": 53544, "departure_utc": "…", "eta_utc": "…",
    "max_risk": "low", "max_risk_score": 0, "average_risk": 0.0,
    "risk_miles": { "low": 790.4, "moderate": 0, "high": 0, "severe": 0, "no_travel": 0 },
    "load_escalated_checkpoints": 0,
    "geometry": { "type": "LineString", "coordinates": [[lon, lat], …] },
    "risk_segments": { "type": "FeatureCollection", "features": [{ "properties": { "checkpoint_index", "risk_level", "risk_score", "start_mile", "end_mile" }, "geometry": {…} }] },
    "checkpoints": [{
      "index", "mile_marker", "segment_miles", "segment_start_mile", "segment_end_mile", "lat", "lon",
      "eta_utc", "offset_seconds", "wind_mph", "wind_gusts_mph", "rain_in_hr", "snow_in_hr", "temp_f", "weather_code",
      "risk_level", "risk_label", "risk_score", "wind_risk", "wind_base_risk", "rain_risk", "snow_risk",
      "load_escalated", "dominant_factor", "reasons": ["…"]
    }]
  }],
  "heatmap": {
    "bounds": [minLon, minLat, maxLon, maxLat], "rows": 5, "cols": 15, "start_time": "…Z",
    "hours": [0, …, 48], "wind": [[rows*cols] × 49], "rain": […], "snow": […], "corridor_mask": [rows*cols],
    "units": { "wind": "mph", "rain": "in/hr", "snow": "in/hr" }
  }
}
```

The heatmap grid is row-major with row 0 at the north edge, values at cell centres, 64–90 cells shaped to the
corridor's aspect ratio. `corridor_mask` is 1 on the routes with a cosine falloff to 0, so the overlay hugs the trip.
Hour `h` is `departure_time + h` hours. Around 55–60 KB uncompressed (responses are gzip-compressed).

Errors are `{"error": "...", "field"?: "..."}`: 400 validation (bad interval, load, coordinates, departure outside the
forecast range, unknown place), 422 no drivable route, 502 upstream failure, 503 Open-Meteo rate limit.

## Frontend

- Full-viewport MapLibre map (CARTO Positron, falling back to OpenFreeMap Positron). The weather heatmap and routes sit
  beneath map labels; unselected routes are muted slate and clickable; the selected route has a dark casing with
  risk-coloured segments; checkpoints are colour-coded with pulsing rings at Severe and No Travel; A/B pins plus a truck
  marker positioned at `departure + slider hour` along the selected route.
- **Heatmap at 60 FPS.** A ~240 px offscreen canvas is filled each frame by interpolating the grid in time (fractional
  hours during playback), upsampling bilinearly with a precomputed Web-Mercator row mapping, multiplying by the
  feathered corridor mask and mapping through RGBA lookup tables (~0.2–0.5 ms per frame). The MapLibre `canvas` source
  is created with `animate: false`; after each draw the app calls `play()` then `pause()`. In MapLibre, `pause()` runs
  `prepare()` while still playing, which uploads the canvas to the WebGL texture synchronously, and `triggerRepaint()`
  draws it. The forecast hour lives in a tiny external store, so playback never re-renders React beyond the timeline
  readout.
- Dispatch panel: place autocomplete (debounced, keyboard accessible), swap, four corridor presets, departure picker
  (next 15 min), load weight with chips and threshold badges, interval control, recommendation or advisory banner,
  ranked route cards with interstate shields and risk-distance bars, and a checkpoint timeline that flies the map to the
  checkpoint and opens its popup. On phones and tablets the panel is a drawer.

## Local setup

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), Node 20.19+ or 22.12+ (Vite 7).

```bash
# Backend
uv venv --python 3.12 backend/.venv
VIRTUAL_ENV=backend/.venv uv pip install -r backend/requirements.txt
cd backend && .venv/bin/python manage.py runserver 127.0.0.1:8000

# Frontend (second terminal); Vite proxies /api to 127.0.0.1:8000
cd frontend && npm install && npm run dev      # http://localhost:5173
```

Environment variables (all optional locally): `DJANGO_DEBUG`, `DJANGO_SECRET_KEY` (required when debug is off),
`ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`, `OSRM_BASE_URL`, `OPEN_METEO_BASE_URL`,
`OPEN_METEO_API_KEY`, `FRONTEND_DIST_DIR`, `LOG_LEVEL`. Frontend: `VITE_API_BASE_URL` (split deployments only).

## Testing

```bash
cd backend && .venv/bin/pytest          # unit, boundary and API integration tests (upstream HTTP is faked)
cd frontend && npx tsc --noEmit && npm run build
```

The suite covers every wind/rain/snow boundary (below, at and above each cut-off), the 30,000/30,001 and
40,000/40,001 lb escalation boundaries and ≥ 55 mph at any weight, every ranking tier and the advisory, checkpoint
sampling at 10/25/50 mi (exact markers, Voronoi weights summing to the total, monotonic ETAs), annotation-based and
fallback ETAs, the corridor grid and mask, hourly interpolation, single-object vs list Open-Meteo payloads, cm→inch
snowfall, batching/caching/retries, three-distinct-route generation, and the API contract including validation errors.

## Deployment

**Vercel (live at https://weather-truck-routing-six.vercel.app).** Root `vercel.json` uses [Vercel Services](https://vercel.com/docs/services) (Beta) to ship both apps
as one project on one domain:

- `frontend` (`root: frontend`, Vite): static SPA with a service-scoped `/(.*) -> /index.html` fallback. Built assets are
  served first, so deep links work.
- `backend` (`root: backend`, entrypoint `config.wsgi:application`): Django as a Python 3.12 function (`.python-version`).
  Dependencies install from `backend/pyproject.toml`. The function sees the original `/api/...` path.
- Top-level rewrites send `/api/(.*)` to `backend` first, then everything else to `frontend`. The frontend calls the
  API on the same origin, so no CORS and no `VITE_API_BASE_URL` are needed.

On Vercel (`VERCEL` is set), settings add `VERCEL_URL`, `VERCEL_BRANCH_URL`, `VERCEL_PROJECT_PRODUCTION_URL` and
`.vercel.app` to `ALLOWED_HOSTS`. `SECURE_PROXY_SSL_HEADER` trusts the proxy's `X-Forwarded-Proto`. Django's own HTTPS
redirect is off there because Vercel's edge already redirects HTTP to HTTPS (no double handling, no loops).
Unknown `/api/` paths return a JSON 404, and hashed `/assets/*` files are cached as immutable.
`.vercelignore` keeps `.venv`, `node_modules`, caches and `frontend/dist` out of uploads.

```bash
vercel link --yes --project weather-truck-routing
vercel env add DJANGO_DEBUG --environment production        # false
vercel env add DJANGO_SECRET_KEY --environment production   # long random value
vercel --prod --yes
```

`vercel build` needs uv 0.9.25 or newer locally. Caches are per function instance, so a cold instance refetches.

**Render (single service).** `render.yaml` defines one Render web service: `build.sh` installs the Python
requirements and builds `frontend/dist`; gunicorn serves the API and WhiteNoise serves the SPA (hashed assets get
immutable caching; unknown non-`/api/` paths fall back to `index.html`). Set `DJANGO_DEBUG=false` and
`DJANGO_SECRET_KEY`. `Procfile` works for Heroku-style hosts.

**Split.** Deploy `backend/` as a web service with `ALLOWED_HOSTS` and `CORS_ALLOWED_ORIGINS=https://your-frontend`,
and build `frontend/` as a static site with `VITE_API_BASE_URL=https://your-api`.

Caches are in-process by design (no Redis), so run one gunicorn worker with threads (`--workers 1 --threads 8`) so
repeat analyses hit the same cache.

**Upstream limits.** The public OSRM demo and Open-Meteo free tier are fine for demos. Open-Meteo counts each coordinate
as a call (about 600 per minute on the free tier); a 10-mile analysis of a long corridor uses about 150–250. For
production volume, point `OSRM_BASE_URL` at your own OSRM and use an Open-Meteo plan (`OPEN_METEO_BASE_URL` plus
`OPEN_METEO_API_KEY`).
