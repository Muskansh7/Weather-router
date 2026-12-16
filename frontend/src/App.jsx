import { useCallback, useMemo, useState } from 'react'
import CheckpointTable from './components/CheckpointTable'
import ErrorBoundary from './components/ErrorBoundary'
import HeatmapControls from './components/HeatmapControls'
import MapView from './components/MapView'
import PlannerForm from './components/PlannerForm'
import RouteCards from './components/RouteCards'
import { fetchHeatmap, planTrip } from './lib/api'
import { dateTime, lbs } from './lib/format'
import { RISK } from './lib/risk'

/** Where the truck is at epoch-ms ``t`` on ``route`` (null if not on the road then). */
function truckPositionAt(route, t) {
  const cps = route.checkpoints
  const times = cps.map((c) => new Date(c.eta).getTime())
  if (t < times[0] || t > times[times.length - 1]) return null
  let i = times.findIndex((x) => x >= t)
  if (i <= 0) return [cps[0].lon, cps[0].lat]
  const f = (t - times[i - 1]) / (times[i] - times[i - 1] || 1)
  const seg = route.segments[i - 1]?.coords
  if (!seg || seg.length < 2) return [cps[i].lon, cps[i].lat]
  // Walk the segment polyline by fraction of its (planar) length — fine at ≤50 mi.
  const lens = seg.slice(1).map((p, k) => Math.hypot(p[0] - seg[k][0], p[1] - seg[k][1]))
  let target = f * lens.reduce((a, b) => a + b, 0)
  for (let k = 0; k < lens.length; k++) {
    if (target <= lens[k]) {
      const g = lens[k] ? target / lens[k] : 0
      return [seg[k][0] + (seg[k + 1][0] - seg[k][0]) * g, seg[k][1] + (seg[k + 1][1] - seg[k][1]) * g]
    }
    target -= lens[k]
  }
  return seg[seg.length - 1]
}

export default function App() {
  const [plan, setPlan] = useState(null)
  const [selectedId, setSelectedId] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [heatmap, setHeatmap] = useState(null)
  const [heatLoading, setHeatLoading] = useState(false)
  const [heatError, setHeatError] = useState('')
  const [hour, setHour] = useState(0)
  const [heatLayer, setHeatLayer] = useState('risk')
  const [heatVisible, setHeatVisible] = useState(true)
  const [playing, setPlaying] = useState(false)
  const [focus, setFocus] = useState(null)

  const submit = useCallback(async (payload) => {
    setLoading(true)
    setError('')
    setPlaying(false)
    try {
      const data = await planTrip(payload)
      setPlan(data)
      setSelectedId(data.recommended_id)
      if (window.matchMedia('(max-width: 900px)').matches) {
        requestAnimationFrame(() => document.querySelector('.recommendation')?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
      }
      // Heatmap loads after routes are on screen so the first paint stays fast.
      setHeatmap(null)
      setHeatError('')
      setHeatLoading(true)
      fetchHeatmap(data.routes.map((r) => r.geometry), payload.load_lbs)
        .then((hm) => {
          // Start the slider at departure time (if it's inside the 48 h window).
          const depHour = (new Date(data.departure) - new Date(hm.t0)) / 3600e3
          setHour(Math.min(hm.hours, Math.max(0, depHour)))
          setHeatmap(hm)
        })
        .catch((e) => setHeatError(e.message))
        .finally(() => setHeatLoading(false))
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [])

  const selected = plan?.routes.find((r) => r.id === selectedId) || null
  const sliderTime = heatmap ? new Date(heatmap.t0).getTime() + hour * 3600e3 : null
  const truckPos = useMemo(
    () => (selected && sliderTime ? truckPositionAt(selected, sliderTime) : null),
    [selected, sliderTime],
  )
  const marks = useMemo(() => {
    if (!heatmap || !selected) return []
    const t0 = new Date(heatmap.t0).getTime()
    const h = (iso) => (new Date(iso).getTime() - t0) / 3600e3
    return [
      { label: 'Depart', hour: h(plan.departure), title: `Departure ${dateTime(plan.departure)}` },
      { label: 'Arrive', hour: h(selected.arrival), title: `${selected.name} arrival ${dateTime(selected.arrival)}` },
    ].filter((m) => m.hour >= 0 && m.hour <= heatmap.hours)
  }, [heatmap, selected, plan])

  return (
    <div className="app">
      <aside className="sidebar">
        <header>
          <h1><span aria-hidden>🚚</span> Weather-Aware Truck Routing</h1>
          <p>Compare three routes by weather risk at your truck’s arrival time, load weight and travel time.</p>
        </header>
        <PlannerForm onSubmit={submit} loading={loading} />
        {error && <div className="alert error" role="alert">{error}</div>}
        {plan && (
          <section className="results">
            <div className="recommendation">
              <div className="rec-title">Recommended: {plan.routes[plan.recommended_id].name}</div>
              <p>{plan.recommendation}</p>
              <div className="meta">
                {plan.origin.label.split(',')[0]} → {plan.destination.label.split(',')[0]} · depart {dateTime(plan.departure)} · {lbs(plan.load_lbs)} · every {plan.interval_mi} mi
              </div>
            </div>
            {plan.warnings.map((w) => <div key={w} className="alert warn">{w}</div>)}
            <RouteCards plan={plan} selectedId={selectedId} onSelect={setSelectedId} />
            {selected && <CheckpointTable route={selected} onFocus={setFocus} />}
            <p className="footnote">
              Ranked by fewest Severe miles → fewest High miles → lowest average risk → shortest time. No-Travel miles rank below everything.
              Each stretch between checkpoints takes the worse of its two checkpoints. Weather sampled at each checkpoint’s ETA.
            </p>
          </section>
        )}
        {!plan && !loading && (
          <section className="empty">
            <h3>How risk is scored</h3>
            <table className="rules">
              <thead><tr><th></th>{RISK.map((r) => <th key={r.key} style={{ color: r.color }}>{r.label}</th>)}</tr></thead>
              <tbody>
                <tr><td>Wind mph</td><td>&lt;25</td><td>25–34</td><td>35–44</td><td>45–54</td><td>≥55</td></tr>
                <tr><td>Rain in/hr</td><td>&lt;0.10</td><td>0.10–0.25</td><td>0.25–0.50</td><td>0.50–1.00</td><td>&gt;1.00</td></tr>
                <tr><td>Snow in/hr</td><td>&lt;0.5</td><td>0.5–1.0</td><td>1.0–2.0</td><td>2.0–3.0</td><td>&gt;3.0</td></tr>
              </tbody>
            </table>
            <p>Load rules: 45–54 mph with &gt;30,000 lb → No Travel; 35–44 mph with &gt;40,000 lb → Severe.</p>
          </section>
        )}
      </aside>
      <main className="map-area">
        <ErrorBoundary fallback="The map failed to render. Your routes are still listed on the left.">
        <MapView
          plan={plan}
          selectedId={selectedId}
          onSelect={setSelectedId}
          heatmap={heatmap}
          hour={hour}
          heatLayer={heatLayer}
          heatVisible={heatVisible}
          focus={focus}
          truckPos={truckPos}
        />
        </ErrorBoundary>
        {plan && (
          <HeatmapControls
            heatmap={heatmap} loading={heatLoading} error={heatError}
            hour={hour} setHour={setHour} layer={heatLayer} setLayer={setHeatLayer}
            visible={heatVisible} setVisible={setHeatVisible} playing={playing} setPlaying={setPlaying}
            marks={marks}
          />
        )}
        <div className="map-legend">
          {RISK.map((r) => <span key={r.key}><i style={{ background: r.color }} />{r.label}</span>)}
          <span><i className="stop-dot" />HOS stop</span>
        </div>
      </main>
    </div>
  )
}
