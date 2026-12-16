import maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { useEffect, useRef, useState } from 'react'
import { duration, dateTime } from '../lib/format'
import { levelColorExpr, riskColor, riskLabel, weatherWord } from '../lib/risk'

const STYLE = 'https://tiles.openfreemap.org/styles/positron'
// Used if the vector style can't load (provider outage, blocked network): data still renders.
const FALLBACK_STYLE = {
  version: 8,
  sources: {
    // Esri's light-grey canvas needs no API key (CARTO's now does).
    esri: {
      type: 'raster',
      tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}'],
      tileSize: 256,
      maxzoom: 16,
      attribution: 'Tiles © Esri — Esri, HERE, Garmin, © OpenStreetMap contributors',
    },
  },
  layers: [
    { id: 'bg', type: 'background', paint: { 'background-color': '#eef0f3' } },
    { id: 'esri', type: 'raster', source: 'esri' },
  ],
}
const EMPTY = { type: 'FeatureCollection', features: [] }
const fc = (features) => ({ type: 'FeatureCollection', features })
const line = (coords, properties) => ({ type: 'Feature', properties, geometry: { type: 'LineString', coordinates: coords } })
const point = (coords, properties) => ({ type: 'Feature', properties, geometry: { type: 'Point', coordinates: coords } })

// Heat colour ramp keyed on density (≈ weight, see radius/intensity tuning below).
const HEAT_COLORS = {
  risk: ['rgba(47,158,91,0)', 'rgba(47,158,91,.30)', 'rgba(224,176,0,.55)', 'rgba(240,122,20,.62)', 'rgba(212,47,47,.68)', 'rgba(107,33,168,.75)'],
  wind: ['rgba(59,130,246,0)', 'rgba(59,130,246,.25)', 'rgba(14,165,233,.45)', 'rgba(250,204,21,.6)', 'rgba(239,68,68,.68)', 'rgba(127,29,29,.78)'],
  precip: ['rgba(56,189,248,0)', 'rgba(56,189,248,.30)', 'rgba(37,99,235,.50)', 'rgba(124,58,237,.6)', 'rgba(190,24,93,.68)', 'rgba(112,26,117,.78)'],
}

function heatWeight(layer) {
  if (layer === 'wind') return ['max', 0, ['min', 1, ['/', ['-', ['coalesce', ['get', 'w'], 0], 10], 50]]]
  if (layer === 'precip') return ['coalesce', ['get', 'p'], 0]
  return ['/', ['coalesce', ['get', 's'], 0], 4]
}
const HEAT_OPACITY = 0.9
const heatId = (h) => `heat-${h}`

function heatColor(layer) {
  const c = HEAT_COLORS[layer]
  return ['interpolate', ['linear'], ['heatmap-density'], 0, c[0], 0.08, c[1], 0.3, c[2], 0.55, c[3], 0.78, c[4], 0.97, c[5]]
}

function popupHtml(cp, route) {
  const w = cp.weather
  const r = cp.risk
  const row = (k, v, hot) => `<tr${hot ? ' class="hot"' : ''}><td>${k}</td><td>${v}</td></tr>`
  return `
    <div class="pop">
      <div class="pop-head" style="border-color:${riskColor(r?.level)}">
        <b>${route.name} · mile ${Math.round(cp.mile)}</b>
        <span class="pill" style="background:${riskColor(r?.level)}">${riskLabel(r?.level)}</span>
      </div>
      <div class="pop-eta">ETA ${dateTime(cp.eta)}</div>
      ${w ? `<table>
        ${row('Wind', `${w.wind_mph} mph <small>(gust ${w.gust_mph})</small>`, r?.wind)}
        ${row('Rain', `${w.rain_in_hr.toFixed(2)} in/hr`, r?.rain)}
        ${row('Snow', `${w.snow_in_hr.toFixed(2)} in/hr`, r?.snow)}
        ${row('Temp', `${Math.round(w.temp_f)}°F ${weatherWord(w.weather_code)}`)}
      </table>` : '<p>Beyond forecast window</p>'}
      ${r?.drivers?.length ? `<div class="pop-why">Driven by ${r.drivers.join(' + ')}${r.load_escalated ? ' · raised by load rule' : ''}</div>` : ''}
    </div>`
}

export default function MapView({ plan, selectedId, onSelect, heatmap, hour, heatLayer, heatVisible, focus, truckPos }) {
  const container = useRef(null)
  const mapRef = useRef(null)
  const labelsRef = useRef([])
  const truckRef = useRef(null)
  const popupRef = useRef(null)
  const planRef = useRef(plan)
  const onSelectRef = useRef(onSelect)
  const [ready, setReady] = useState(false)
  useEffect(() => {
    planRef.current = plan
    onSelectRef.current = onSelect
  })

  // --- init once -----------------------------------------------------------
  useEffect(() => {
    const map = new maplibregl.Map({
      container: container.current,
      style: STYLE,
      center: [-96, 38.5],
      zoom: 3.6,
      attributionControl: { compact: true },
    })
    mapRef.current = map
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right')
    map.addControl(new maplibregl.ScaleControl({ unit: 'imperial' }), 'bottom-right')
    popupRef.current = new maplibregl.Popup({ closeButton: true, maxWidth: '280px', offset: 10 })
    // Swap to the raster basemap only if the vector style itself fails (or never
    // arrives); a slow but working style is left alone.
    let loaded = false
    let fellBack = false
    const fallback = () => {
      if (loaded || fellBack) return
      fellBack = true
      map.setStyle(FALLBACK_STYLE)
    }
    const timer = setTimeout(fallback, 20000)
    map.on('error', (e) => {
      if (!loaded && /style|openfreemap/i.test(String(e?.error?.message || e?.error?.url || ''))) fallback()
    })

    map.on('load', () => {
      loaded = true
      clearTimeout(timer)
      for (const id of ['routes', 'segments', 'checkpoints', 'stops', 'endpoints']) {
        map.addSource(id, { type: 'geojson', data: EMPTY })
      }
      map.addLayer({
        id: 'routes-alt', type: 'line', source: 'routes', filter: ['!', ['get', 'selected']],
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: { 'line-color': '#5b6573', 'line-width': ['interpolate', ['linear'], ['zoom'], 4, 3, 10, 6], 'line-opacity': 0.55 },
      })
      map.addLayer({
        id: 'routes-casing', type: 'line', source: 'routes', filter: ['get', 'selected'],
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: { 'line-color': '#ffffff', 'line-width': ['interpolate', ['linear'], ['zoom'], 4, 8, 10, 13] },
      })
      map.addLayer({
        id: 'segments', type: 'line', source: 'segments',
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: { 'line-color': levelColorExpr, 'line-width': ['interpolate', ['linear'], ['zoom'], 4, 5, 10, 9] },
      })
      map.addLayer({
        id: 'checkpoints', type: 'circle', source: 'checkpoints',
        paint: {
          'circle-color': levelColorExpr,
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 4, ['case', ['get', 'selected'], 4.5, 3], 10, ['case', ['get', 'selected'], 8, 4]],
          'circle-stroke-color': '#fff',
          'circle-stroke-width': ['case', ['get', 'selected'], 2, 1],
          'circle-opacity': ['case', ['get', 'selected'], 1, 0.6],
          'circle-stroke-opacity': ['case', ['get', 'selected'], 1, 0.6],
        },
      })
      map.addLayer({
        id: 'stops', type: 'circle', source: 'stops',
        paint: { 'circle-color': '#1f2937', 'circle-radius': 5.5, 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 },
      })
      map.addLayer({
        id: 'endpoints', type: 'circle', source: 'endpoints',
        paint: { 'circle-color': ['match', ['get', 'kind'], 'origin', '#111827', '#2563eb'], 'circle-radius': 8, 'circle-stroke-color': '#fff', 'circle-stroke-width': 3 },
      })

      map.on('click', 'checkpoints', (e) => {
        const f = e.features[0]
        const route = planRef.current?.routes[f.properties.route]
        const cp = route?.checkpoints[f.properties.idx]
        if (!cp) return
        if (f.properties.route !== undefined) onSelectRef.current(f.properties.route)
        popupRef.current.setLngLat([cp.lon, cp.lat]).setHTML(popupHtml(cp, route)).addTo(map)
      })
      map.on('click', 'routes-alt', (e) => onSelectRef.current(e.features[0].properties.id))
      map.on('click', 'stops', (e) => {
        const p = e.features[0].properties
        popupRef.current.setLngLat(e.lngLat)
          .setHTML(`<div class="pop"><b>${p.type === 'rest' ? '10-hour rest' : '30-min break'}</b><div class="pop-eta">Mile ${p.mile} · ${dateTime(p.eta)}</div></div>`)
          .addTo(map)
      })
      for (const id of ['checkpoints', 'routes-alt', 'stops']) {
        map.on('mouseenter', id, () => { map.getCanvas().style.cursor = 'pointer' })
        map.on('mouseleave', id, () => { map.getCanvas().style.cursor = '' })
      }
      setReady(true)
    })
    return () => { clearTimeout(timer); map.remove(); mapRef.current = null; setReady(false) }
  }, [])

  // --- routes, checkpoints, labels ----------------------------------------
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    labelsRef.current.forEach((m) => m.remove())
    labelsRef.current = []
    if (!plan) {
      for (const id of ['routes', 'segments', 'checkpoints', 'stops', 'endpoints']) map.getSource(id).setData(EMPTY)
      return
    }
    const sel = plan.routes.find((r) => r.id === selectedId) || plan.routes[0]
    map.getSource('routes').setData(fc(plan.routes.map((r) => line(r.geometry, { id: r.id, selected: r.id === sel.id }))))
    map.getSource('segments').setData(fc(sel.segments.map((s) => line(s.coords, { level: s.level }))))
    // Selected route's checkpoints last so they draw on top.
    const cps = []
    for (const r of [...plan.routes].sort((a, b) => (a.id === sel.id) - (b.id === sel.id))) {
      r.checkpoints.forEach((c, idx) => cps.push(point([c.lon, c.lat], { route: r.id, idx, level: c.risk?.level ?? -1, selected: r.id === sel.id })))
    }
    map.getSource('checkpoints').setData(fc(cps))
    map.getSource('stops').setData(fc(sel.stops.map((s) => point([s.lon, s.lat], s))))
    map.getSource('endpoints').setData(fc([
      point([plan.origin.lon, plan.origin.lat], { kind: 'origin' }),
      point([plan.destination.lon, plan.destination.lat], { kind: 'destination' }),
    ]))

    // Route summary labels placed at different points along each route so they don't stack.
    plan.routes.forEach((r, i) => {
      const g = r.geometry
      const at = g[Math.floor(g.length * [0.5, 0.38, 0.62][i % 3])] || g[0]
      const el = document.createElement('button')
      el.className = `route-label ${r.id === sel.id ? 'sel' : ''} ${r.id === plan.recommended_id ? 'rec' : ''}`
      el.innerHTML = `<b>${r.name.replace('Route ', '')}</b>${r.id === plan.recommended_id ? '★ ' : ''}${duration(r.duration_s)} · <span style="color:${riskColor(r.max_level)}">●</span> ${Math.round(r.miles_by_level.severe + r.miles_by_level.no_travel)} sev mi`
      el.title = `${r.name}: ${Math.round(r.distance_mi)} mi, worst ${riskLabel(r.max_level)}`
      el.onclick = (e) => { e.stopPropagation(); onSelectRef.current(r.id) }
      labelsRef.current.push(new maplibregl.Marker({ element: el, anchor: 'bottom' }).setLngLat(at).addTo(map))
    })
  }, [plan, selectedId, ready])

  // Fit to a new plan (not on every selection change).
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map || !plan) return
    const [minx, miny, maxx, maxy] = plan.bbox
    map.fitBounds([[minx, miny], [maxx, maxy]], { padding: { top: 70, bottom: 150, left: 60, right: 60 }, duration: 900 })
    popupRef.current?.remove()
  }, [plan, ready])

  // --- heatmap data: one pre-built source + layer per forecast hour ------------
  // Scrubbing then only changes layer opacity/visibility (no re-tiling), and
  // fractional hours crossfade between neighbouring forecasts for smooth motion.
  const heatHoursRef = useRef(0)
  const [heatTick, setHeatTick] = useState(0)
  const shownRef = useRef([])
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    for (let h = 0; h <= heatHoursRef.current; h++) {
      if (map.getLayer(heatId(h))) map.removeLayer(heatId(h))
      if (map.getSource(heatId(h))) map.removeSource(heatId(h))
    }
    shownRef.current = []
    heatHoursRef.current = 0
    if (!heatmap) return
    const H = heatmap.hours
    const meanLat = heatmap.cells.reduce((a, c) => a + c[1], 0) / heatmap.cells.length
    const cosLat = Math.cos((meanLat * Math.PI) / 180)
    // Kernel radius = 2 grid cells measured north–south (Mercator stretches latitude by 1/cos φ).
    const cellPx = ((heatmap.step_deg * 512) / 360) / cosLat
    const R = 2 * cellPx
    // MapLibre's kernel is exp(-4.5·(d/R)²) unnormalised; on a regular grid the summed
    // overlap is 2π(R/3)² / (cellx·celly). Dividing it out makes density ≈ weight.
    const intensity = (9 * cosLat) / (8 * Math.PI)
    const radius = ['interpolate', ['exponential', 2], ['zoom'], 0, R, 14, R * 2 ** 14]
    for (let h = 0; h <= H; h++) {
      const features = heatmap.cells.map((c, i) => {
        const rain = heatmap.rain[i][h]
        const snow = heatmap.snow[i][h]
        return point(c, {
          s: heatmap.score[i][h],
          w: heatmap.wind[i][h],
          p: rain == null ? null : Math.min(1, Math.max(rain / 1.0, snow / 3.0) * 1.6),
        })
      })
      map.addSource(heatId(h), { type: 'geojson', data: fc(features) })
      map.addLayer({
        id: heatId(h), type: 'heatmap', source: heatId(h),
        layout: { visibility: 'none' },
        paint: {
          'heatmap-weight': heatWeight(heatLayer),
          'heatmap-color': heatColor(heatLayer),
          'heatmap-intensity': intensity,
          'heatmap-radius': radius,
          'heatmap-opacity': 0,
          'heatmap-opacity-transition': { duration: 0 },
        },
      }, 'routes-alt')
    }
    heatHoursRef.current = H
    setHeatTick((t) => t + 1) // apply the current hour to the new layers
  }, [heatmap, ready]) // eslint-disable-line react-hooks/exhaustive-deps


  // Layer type change: re-style every hour layer (rare, user-initiated).
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    for (let h = 0; h <= heatHoursRef.current; h++) {
      if (!map.getLayer(heatId(h))) continue
      map.setPaintProperty(heatId(h), 'heatmap-weight', heatWeight(heatLayer))
      map.setPaintProperty(heatId(h), 'heatmap-color', heatColor(heatLayer))
    }
  }, [heatLayer, heatTick, ready])

  // Slider: show floor(hour) and ceil(hour), crossfaded.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map || !heatmap || !map.getLayer(heatId(0))) return
    const H = heatHoursRef.current
    const x = Math.max(0, Math.min(H, hour))
    const i0 = Math.floor(x)
    const i1 = Math.min(H, i0 + 1)
    const f = x - i0
    const want = heatVisible ? (f < 0.02 || i0 === i1 ? [[i0, 1]] : [[i0, 1 - f], [i1, f]]) : []
    const keep = new Set(want.map(([h]) => h))
    for (const h of shownRef.current) {
      if (!keep.has(h) && map.getLayer(heatId(h))) map.setLayoutProperty(heatId(h), 'visibility', 'none')
    }
    for (const [h, a] of want) {
      map.setPaintProperty(heatId(h), 'heatmap-opacity', HEAT_OPACITY * a)
      map.setLayoutProperty(heatId(h), 'visibility', 'visible')
    }
    shownRef.current = [...keep]
  }, [hour, heatVisible, heatTick, heatmap, ready])

  // --- focus a checkpoint from the table -----------------------------------
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map || !focus) return
    const route = plan?.routes.find((r) => r.id === selectedId)
    map.flyTo({ center: [focus.lon, focus.lat], zoom: Math.max(map.getZoom(), 7), duration: 700 })
    if (route) popupRef.current.setLngLat([focus.lon, focus.lat]).setHTML(popupHtml(focus, route)).addTo(map)
  }, [focus]) // eslint-disable-line react-hooks/exhaustive-deps

  // --- truck position at the slider's time ----------------------------------
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    if (!truckPos) { truckRef.current?.remove(); truckRef.current = null; return }
    if (!truckRef.current) {
      const el = document.createElement('div')
      el.className = 'truck'
      el.textContent = '🚚'
      el.title = 'Truck position at the selected forecast hour'
      truckRef.current = new maplibregl.Marker({ element: el }).setLngLat(truckPos).addTo(map)
    } else {
      truckRef.current.setLngLat(truckPos)
    }
  }, [truckPos, ready])

  return <div className="map" ref={container} />
}
