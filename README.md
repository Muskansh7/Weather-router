# Weather-Aware Truck Routing

A React + Django app that helps a truck driver pick the safest of three routes, using the forecast **at the truck's arrival time at each checkpoint**, the load weight and travel time.

**Live demo:** _LIVE_URL_ · **Walkthrough:** _LOOM_URL_


## What it does

1. Enter an origin, destination, departure time and load weight. Pick checkpoint spacing (10 / 25 / 50 mi) and decide whether to include hours-of-service stops.
2. The backend fetches **3 distinct truck routes**. It samples each one every N miles and works out the truck's ETA at every checkpoint. Then it pulls the hourly forecast for exactly that place and time.
3. Each checkpoint is classified with the risk table and the load rules. Each route gets miles per risk level, an average risk and a total trip time.
4. Routes are ranked by **fewest Severe miles → fewest High miles → lowest average risk → shortest time**. The winning route comes with a one-line explanation of why it won.
5. The map shows all three routes. The selected route is colored segment by segment by risk, and every checkpoint opens a popup with its ETA, weather and the factors driving its risk. A **0–48 h corridor heatmap** (risk, wind or precipitation) has a slider and autoplay, and a truck marker shows where the truck will be at the slider's time.

## Architecture

```
frontend/  React 19 + Vite + MapLibre GL
  App.jsx                 state, plan → heatmap flow, truck position at slider time
  components/MapView.jsx  routes, risk segments, checkpoints, popups, per-hour heatmap layers
  components/…            form + geocoder autocomplete, route cards, checkpoint table, slider
backend/   Django 5 (plain JSON views, no ORM needed)
  routing/risk.py         risk table + load rules (pure functions)
  routing/recommend.py    ranking + explanation (pure)
  routing/hos.py          hours-of-service timing (pure)
  routing/geo.py          distance, interpolation, simplification, overlap
  routing/planner.py      routes → checkpoints/ETAs → weather → risk → ranking; heatmap cube
  routing/services/       OpenRouteService / OSRM, Open-Meteo / OpenWeather, geocoding, mocks
```

The built React app is served by Django through WhiteNoise, so the whole thing deploys as **one Docker service** with no CORS setup in production.

### API

| Endpoint | Purpose |
|---|---|
| `GET /api/geocode?q=` | Autocomplete (ORS Pelias, Open-Meteo geocoder fallback) |
| `POST /api/plan` | `{origin, destination, departure, load_lbs, interval_mi, hos_enabled}` → 3 ranked routes with checkpoints, ETAs, weather, risk, miles by level, recommendation |
| `POST /api/heatmap` | `{lines, load_lbs}` → corridor grid × 49 hours of risk score, wind, rain and snow |
| `GET /api/health` | Shows which providers are active |

## Providers

| Need | Primary | Fallback |
|---|---|---|
| Routing | **OpenRouteService `driving-hgv`**: truck profile, with gross weight (35,000 lb tare + load) passed as a restriction | Public OSRM (car profile) |
| Weather | **Open-Meteo** hourly forecast: free, 16 days, many points per call, native mph/inches | **MET Norway** (api.met.no, keyless, hourly), then OpenWeatherMap |
| Geocoding | ORS Pelias autocomplete (`api.heigit.org`) | Open-Meteo geocoding |
| Basemap | OpenFreeMap vector tiles | CARTO raster tiles |

Open-Meteo's free quota is per IP, and cloud hosts share IPs, so when it answers "daily limit exceeded" the app switches to MET Norway for an hour automatically. MET Norway reports liquid precipitation, so it's split into rain or snow by temperature, using a 10:1 snow-to-water ratio. Every key is optional. With no keys at all, the app still works on OSRM and Open-Meteo. ORS calls use the current `api.heigit.org` endpoints (the old `api.openrouteservice.org` host now returns 410), and the key is sent as a header so it never lands in URLs or logs.

## Decisions and interpretations

These are the places where the brief is open to interpretation, and what I chose:

- **Overlapping band edges.** The table puts 0.25, 0.50 and 1.00 in two bands each. Every band is **lower-bound inclusive**, and *No Travel* for rain and snow is **strictly greater** than the top value, because the table writes `>1.00` / `>3.0`. So rain 0.25 counts as High, rain 1.00 as Severe and rain 1.01 as No Travel. Wind 55 is No Travel, because the table writes `≥55`. All of these edges are unit-tested.
- **Checkpoint risk** is the worst of wind, rain and snow, after the load rules are applied. Load rules can only raise risk: 45–54 mph with more than 30,000 lb becomes No Travel, and 35–44 mph with more than 40,000 lb becomes Severe. "More than" is strict, so exactly 30,000 lb doesn't trigger the rule. The UI marks checkpoints raised by a load rule with ⚖.
- **Risk miles.** Each stretch between two checkpoints takes the **worse** of its two end checkpoints. This is the conservative choice, because a storm at either end affects the whole stretch.
- **Average risk** is distance-weighted on a 0–4 scale (Low = 0 … No Travel = 4).
- **No Travel vs. Severe.** The brief's ranking doesn't mention No Travel. Any route with No-Travel miles ranks below every route without them. If every route has some, the UI says so and suggests delaying departure.
- **Tie-breaking.** Miles are compared to 0.1 mi and average risk to 0.01, so floating-point noise can't decide which route wins.
- **Time semantics.** Weather is read at each checkpoint's ETA. Wind is interpolated between hours. Precipitation comes from the hour *ending* after arrival, since Open-Meteo hourly values are totals for the preceding hour. Wind means sustained 10 m wind; gusts appear in popups but aren't scored, because the brief says "wind".
- **Truck ETAs.** Segment speeds are capped at 65 mph. Hours-of-service is on by default: a 30-minute break after 8 h of driving and a 10-hour rest after 11 h. On a 15-hour trip, this moves the second half of the checkpoints by about 10 hours, which completely changes which weather the truck meets. You can toggle it off.
- **Three routes.** ORS only returns native alternatives on shorter trips. When fewer than 3 come back, the planner adds detour waypoints on either side of the direct line. It keeps a candidate only if it overlaps existing routes by less than 75% and takes no more than 1.6× the fastest time.
- **Heatmap window.** The 0–48 h window runs from **now**, as the brief describes it. "Depart" and "Arrive" marks on the slider show where the trip falls in it.
- **Forecast horizon.** Departures are allowed up to 15 days ahead. Checkpoints beyond the forecast are shown as *Unknown*, counted separately and flagged.

## Performance

- **One weather call per trip.** All checkpoints on all routes are snapped to a 0.1° grid (about 7 mi, finer than the forecast models resolve), de-duplicated and fetched in batches of 50, in parallel. Results are cached per grid cell and UTC day for 30 minutes.
- **The heatmap never waits on the network while you scrub.** The full 49-hour cube arrives in one response, and every hour is pre-built as its own MapLibre layer. Moving the slider only changes the opacity of two neighboring layers, which **crossfades between forecast hours** with no re-tiling: about 2 ms of main-thread work per step in testing.
- The kernel radius is corrected for Mercator stretching and its intensity is normalized for grid overlap. That keeps the heatmap smooth with no banding, and keeps color proportional to the value at every zoom level.
- The routes show up first and the heatmap loads in the background. Route geometry is simplified with Douglas–Peucker before it's sent to the browser, and hashed assets are served with immutable cache headers.

## Run locally

```bash
# backend
python -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements-dev.txt
cp .env.example .env            # add ORS_API_KEY (optional)
cd backend && python manage.py runserver

# frontend (new terminal)
cd frontend && npm install && npm run dev   # http://localhost:5173 (proxies /api to :8000)
```

Set `PROVIDER_MODE=mock` to work fully offline. It uses synthetic routes and a drifting storm cell.

## Tests

```bash
cd backend && pytest -q      # 86 tests
```

The tests cover every risk band edge, all the load rules, the continuous heatmap score staying inside its band, ranking priorities and tie-breaks, the explanation text, HOS timing, checkpoint spacing, geometry helpers, ORS and Open-Meteo parsing (including time semantics) using canned responses, ORS → OSRM fallback, detour alternatives, and end-to-end API invariants: ETAs increase along each route, miles by level add up to the route length, heavier loads never lower risk, and the HOS toggle lengthens the trip.

## Deploy

The repo includes a `Dockerfile` (multi-stage: Node build, then a slim Python image running gunicorn) and a `render.yaml` blueprint. On Render: **New → Blueprint → this repo**, then paste `ORS_API_KEY` when asked. `DJANGO_SECRET_KEY` is generated automatically.

## Limitations

- The free OSRM fallback uses car routing. Truck restrictions only apply when ORS is available.
- Open-Meteo's free tier is for non-commercial use, which is fine for this assessment.
- Times are shown in the viewer's browser time zone.
