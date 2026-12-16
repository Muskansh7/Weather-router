import { useEffect, useRef } from 'react'
import { dateTime } from '../lib/format'

const LAYERS = [
  { key: 'risk', label: 'Risk', legend: ['Low', 'Moderate', 'High', 'Severe', 'No Travel'], grad: 'linear-gradient(90deg,#2f9e5b55,#e0b000,#f07a14,#d42f2f,#6b21a8)' },
  { key: 'wind', label: 'Wind', legend: ['10', '25', '35', '45', '60 mph'], grad: 'linear-gradient(90deg,#3b82f633,#0ea5e9,#facc15,#ef4444,#7f1d1d)' },
  { key: 'precip', label: 'Rain / snow', legend: ['light', '', 'heavy', '', 'extreme'], grad: 'linear-gradient(90deg,#38bdf833,#2563eb,#7c3aed,#be185d,#701a75)' },
]

export default function HeatmapControls({ heatmap, loading, error, hour, setHour, layer, setLayer, visible, setVisible, playing, setPlaying, marks }) {
  const raf = useRef(null)

  // Smooth autoplay: 2.5 forecast hours per second, crossfading between hours.
  useEffect(() => {
    if (!playing || !heatmap) return
    let last = performance.now()
    const tick = (now) => {
      const dt = (now - last) / 1000
      last = now
      setHour((h) => (h + dt * 2.5 > heatmap.hours ? 0 : h + dt * 2.5))
      raf.current = requestAnimationFrame(tick)
    }
    raf.current = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf.current)
  }, [playing, heatmap, setHour])

  const t = heatmap ? new Date(new Date(heatmap.t0).getTime() + hour * 3600e3).toISOString() : null
  const cfg = LAYERS.find((l) => l.key === layer)

  return (
    <div className="heat-panel">
      <div className="heat-top">
        <strong>Weather along corridor</strong>
        <div className="segmented small">
          {LAYERS.map((l) => (
            <button key={l.key} className={layer === l.key ? 'on' : ''} onClick={() => setLayer(l.key)}>{l.label}</button>
          ))}
        </div>
        <label className="toggle small">
          <input type="checkbox" checked={visible} onChange={(e) => setVisible(e.target.checked)} /> Show
        </label>
      </div>
      {loading && <div className="heat-status"><i className="spinner small" /> Loading 48-hour forecast grid…</div>}
      {error && <div className="heat-status err">{error}</div>}
      {heatmap && (
        <>
          <div className="slider-row">
            <button className="play" onClick={() => setPlaying(!playing)} aria-label={playing ? 'Pause' : 'Play'}>{playing ? '❚❚' : '▶'}</button>
            <div className="slider-wrap">
              <input
                type="range" min="0" max={heatmap.hours} step="0.1" value={hour}
                onChange={(e) => { setPlaying(false); setHour(Number(e.target.value)) }}
                aria-label="Forecast hour"
              />
              {marks.map((m) => (
                <span key={m.label} className="mark" style={{ left: `${(m.hour / heatmap.hours) * 100}%` }} title={m.title}>{m.label}</span>
              ))}
            </div>
            <div className="hour-label"><b>+{Math.floor(hour)}h{hour % 1 >= 0.05 ? ` ${String(Math.round((hour % 1) * 60)).padStart(2, '0')}m` : ''}</b><span>{dateTime(t)}</span></div>
          </div>
          <div className="legend">
            <div className="grad" style={{ background: cfg.grad }} />
            <div className="ticks">{cfg.legend.map((l, i) => <span key={i}>{l}</span>)}</div>
          </div>
        </>
      )}
    </div>
  )
}
