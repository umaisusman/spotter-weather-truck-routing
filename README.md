# Weather-Aware Truck Routing

Full-stack coding assessment by **Muhammad Umais Usman**.

A dispatcher enters an origin, destination, departure date/time, and load
weight. The app generates up to 3 route options, samples forecast weather
along each route at the truck's estimated arrival time at every checkpoint,
classifies risk per checkpoint, recommends the safest route, and shows a
0-48h weather heatmap over the trip corridor.

## Architecture

```
frontend/   React + Vite + Leaflet (map, route cards, checkpoint table, heatmap slider)
backend/    Django (JSON API, no database models needed)
  api/views.py                  /api/routes/, /api/heatmap/, /api/health/
  api/services/geocoding.py     Nominatim geocoding (cached)
  api/services/routing.py       OSRM routing + checkpoint sampling / ETA interpolation
  api/services/weather.py       Open-Meteo batched weather + corridor points
  api/services/risk.py          Risk thresholds, load rules, recommendation ordering
  api/tests/                    Threshold/boundary/load/recommendation tests + mocked endpoint tests
```

Data flow: geocode origin/destination (Nominatim) -> OSRM driving routes with
`alternatives=3` -> sample checkpoints every 10/25/50 miles (default 25) ->
batch **all** checkpoints across all routes into Open-Meteo calls (40
locations per request, comma-separated lat/lon) -> pick the hourly forecast
nearest each checkpoint's ETA -> classify risk -> aggregate miles-by-risk ->
recommend.

## APIs used (all free, no keys)

| Purpose | API |
|---|---|
| Geocoding | OpenStreetMap Nominatim `https://nominatim.openstreetmap.org/search` |
| Routing | OSRM public demo `https://router.project-osrm.org/route/v1/driving/{lon,lat};{lon,lat}?alternatives=3&overview=full&geometries=geojson` |
| Weather | Open-Meteo `https://api.open-meteo.com/v1/forecast` with `hourly=wind_speed_10m,wind_gusts_10m,precipitation,rain,snowfall`, `wind_speed_unit=mph`, `precipitation_unit=inch` |
| Map tiles | OpenStreetMap via Leaflet |

**Units note (verified against the live API):** with
`precipitation_unit=inch`, Open-Meteo's `hourly_units` reports `snowfall` in
**inches** (its default is cm), `rain`/`precipitation` in inches, and wind in
mph. The backend still checks `hourly_units` and converts cm/mm defensively.
Hourly precipitation values are totals for the preceding hour, so they are
treated as in/hr rates. **Effective wind for risk = max(sustained, gusts)** —
gusts are what push a loaded trailer; both values are returned per checkpoint
so the choice is transparent.

## Risk logic (exact spec thresholds)

| Level | Wind (mph) | Rain (in/hr) | Snow (in/hr) |
|---|---|---|---|
| Low | < 25 | < 0.10 | < 0.5 |
| Moderate | 25-34 | 0.10-0.25 | 0.5-1.0 |
| High | 35-44 | 0.25-0.50 | 1.0-2.0 |
| Severe | 45-54 | 0.50-1.00 | 2.0-3.0 |
| No Travel | >= 55 | > 1.00 | > 3.0 |

- Checkpoint risk = max(wind, rain, snow). Lower bounds are inclusive
  (25 mph = Moderate; 1.00 in/hr rain = Severe since No Travel is *above*
  1.00; 3.0 in/hr snow = Severe).
- Load rules: >= 55 mph wind is No Travel for any load; 45-54 mph with load
  > 30,000 lb -> No Travel; 35-44 mph with load > 40,000 lb -> at least
  Severe. Load adjustment never lowers a risk raised by rain/snow.

## Recommendation ordering

Each checkpoint represents the segment to the next checkpoint (its
`segment_miles`; the final checkpoint represents 0 mi), so miles-by-risk sums
to the route distance. Routes are ranked by:

1. **Fewest No Travel miles** — No Travel is worse than Severe, so it is the
   primary key rather than being folded into Severe miles (documented choice).
2. Fewest Severe miles
3. Fewest High miles
4. Lowest mileage-weighted average risk score
5. Shortest travel time

Sort key: `(no_travel_miles, severe_miles, high_miles, average_risk_score, duration_seconds)`

## Heatmap

`POST /api/heatmap/` samples corridor points every ~25 miles along all routes
with lateral offsets of 0 / +20 / -20 miles perpendicular to travel
(de-duplicated, capped at 160 points), batch-fetches Open-Meteo hourly
forecasts, and returns 49 hourly risk entries per point (hour 0-48 from the
current UTC hour, load rules applied). The frontend slider (0-48h) redraws
translucent risk-colored circles on the map; Low-risk points are not drawn so
hazard areas stand out.

## How to run

Backend (Python 3.10+):

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r ../requirements.txt
python manage.py runserver          # http://127.0.0.1:8000
python manage.py test               # 16 tests
```

Frontend (Node 18+):

```bash
cd frontend
npm install
npm run dev                         # http://localhost:5173 (proxies /api to :8000)
npm run build                       # production build into frontend/dist
```

CORS is enabled for the Vite dev origin (`django-cors-headers`, configurable
via `CORS_ALLOWED_ORIGINS`). See `.env.example` for all environment variables.

## Demo fallback (never a blank UI)

If Nominatim, OSRM, or Open-Meteo is unreachable, `/api/routes/` and
`/api/heatmap/` return a deterministic seeded synthetic response in the exact
same shape, flagged `"demo": true` with a `demo_reason`; the frontend shows a
visible "Demo data" banner. A synthetic weather front sits mid-corridor and
drifts over 48h, so checkpoint colors and the heatmap slider still behave
realistically, and risk/recommendation run through the real code paths.
Invalid place names still return an error (only *unavailable* services
degrade). Force demo mode for an offline rehearsal with `DEMO_MODE=1` in the
backend environment or `{"demo": true}` in the request body.

## Deployment

**Backend on Render** (Blueprint included): New -> Blueprint -> select this
repo; `render.yaml` creates the Django web service (gunicorn + WhiteNoise,
`DJANGO_DEBUG=0`, generated secret key, health check `/api/health/`).
**Frontend on Vercel**: import the repo, set Root Directory to `frontend`
(framework preset: Vite), and set environment variable
`VITE_API_BASE=https://<your-render-service>.onrender.com`. Then set
`CORS_ALLOWED_ORIGINS` on Render to the Vercel URL and redeploy the backend.
Railway works the same way: root directory `backend`, start command
`gunicorn config.wsgi:application --bind 0.0.0.0:$PORT`.
**Docker (any host / local)**: `docker compose up --build`, then open
http://localhost:8080 (nginx serves the React build and proxies `/api` to
the Django/gunicorn container).

## Suggested Loom demo (verified live 2026-12-08, forecast will drift)

A Montana wind event makes the risk colors and load rules visible:

1. **Recommendation trade-off**: Chicago, IL -> Dallas, TX, departure
   2026-12-08 18:00 UTC, load 45,000 lb. Two routes returned; the recommended
   one was the *longer/slower* route (924.6 mi, 17.29 h, 0 Moderate miles)
   over the shorter one (966.9 mi, 17.03 h, 100 Moderate miles) — risk beats
   travel time, per the ordering above.
2. **Severe / No Travel colors + heatmap**: Great Falls, MT -> Fargo, ND,
   departure 2026-12-09 06:00 UTC, load 45,000 lb: 75 No-Travel miles,
   350 Severe miles, 185.5 Moderate miles, average risk 2.09. Drag the
   0-48h slider to watch the corridor heat up and clear.
3. **Load rule in isolation**: Great Falls, MT -> Billings, MT at the same
   departure: at 20,000 lb the worst segment is High (25 mi); at 45,000 lb
   the same 35 mph wind becomes Severe (35-44 mph + >40,000 lb rule).

Re-check these the morning of recording (forecasts change); if the weather
has cleared, pick another northern route or rehearse with `DEMO_MODE=1`.

### Loom outline (5-10 min)

- 0:00 Problem + what was built (React/Leaflet + Django, free APIs, no keys).
- 0:45 Live demo 1 (Chicago -> Dallas): inputs, route cards, why the slower
  route is recommended, checkpoint table + map popups (ETA-based weather).
- 2:30 Live demo 2 (Great Falls -> Fargo): Severe/No-Travel checkpoints,
  heatmap slider 0-48h, departure-time decision.
- 4:00 Load-rule contrast (20k vs 45k lb, same weather, different risk).
- 5:00 Code tour: `risk.py` thresholds/load rules, checkpoint sampling +
  ETA interpolation, batched Open-Meteo calls, recommendation sort key.
- 7:00 Tests (16, incl. boundary values), demo fallback, deployment
  (Render + Vercel / docker compose), limitations (OSRM alternatives < 3,
  constant-speed ETA, public API rate limits).

## Example

Request:

```http
POST /api/routes/
Content-Type: application/json

{
  "origin": "Dallas, TX",
  "destination": "Denver, CO",
  "departure_time": "2026-12-08T04:48:43Z",
  "load_weight_lb": 35000,
  "sample_interval_miles": 25
}
```

Response (abridged; live run, 2026-12-08 — OSRM returned 2 alternatives for
this pair):

```json
{
  "route_count": 2,
  "recommended_index": 0,
  "routes": [
    {
      "distance_miles": 795.2,
      "duration_hours": 14.34,
      "arrival_time": "2026-12-08T19:09:17+00:00",
      "recommended": true,
      "summary": {"no_travel_miles": 0.0, "severe_miles": 0.0, "high_miles": 0.0,
                  "moderate_miles": 0.0, "low_miles": 795.1,
                  "average_risk_score": 0.0, "average_risk_label": "Low"},
      "checkpoints": [
        {"lat": 32.77627, "lon": -96.79686, "distance_along_miles": 0.0,
         "segment_miles": 25.0, "eta": "2026-12-08T04:48:43+00:00",
         "wind_mph": 1.5, "gust_mph": 8.7, "effective_wind_mph": 8.7,
         "rain_in_hr": 0.0, "snow_in_hr": 0.0,
         "risk_level": 0, "risk_label": "Low", "load_adjusted": false}
      ],
      "geometry": [[32.77594, -96.79675], "..."]
    }
  ]
}
```

## Assumptions and limitations

- **OSRM alternatives may return fewer than 3 routes** (Dallas -> Denver
  returns 2). The API returns however many OSRM provides (1-3) and the UI
  renders all of them; `route_count` makes this explicit.
- Checkpoint ETA assumes constant average speed (OSRM provides one duration
  per route): `ETA = departure + duration * distance_along / total_distance`.
  No rest stops, fuel stops, traffic, or hours-of-service rules.
- Weather is the hourly forecast nearest the ETA (up to 30 min off);
  Open-Meteo forecast horizon is 16 days — departures beyond that get the
  nearest available hour and should be treated as indicative only.
- Naive `departure_time` values (no timezone) are treated as UTC; the
  frontend sends full ISO timestamps with timezone.
- Public Nominatim/OSRM demo servers are rate-limited and not for production
  traffic; a production version would self-host OSRM/Nominatim or use a
  commercial routing/geocoding provider, add caching, and persist trips.
- Risk is sampled at checkpoints, not continuously; conditions between
  checkpoints are represented by the checkpoint at the segment start.
