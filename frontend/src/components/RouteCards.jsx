import { duration, miles, time } from '../lib/format'
import { RISK, riskColor, riskLabel } from '../lib/risk'

/** A horizontal strip showing the route's risk mile by mile. */
function RiskStrip({ route }) {
  const total = route.distance_mi || 1
  return (
    <div className="strip" aria-hidden>
      {route.segments.map((s, i) => (
        <span key={i} style={{ width: `${((s.to_mi - s.from_mi) / total) * 100}%`, background: riskColor(s.level) }} />
      ))}
    </div>
  )
}

export default function RouteCards({ plan, selectedId, onSelect }) {
  const ordered = [...plan.routes].sort((a, b) => a.rank - b.rank)
  return (
    <div className="cards">
      {ordered.map((r) => {
        const m = r.miles_by_level
        const rec = r.id === plan.recommended_id
        return (
          <button
            key={r.id}
            className={`card ${selectedId === r.id ? 'selected' : ''} ${rec ? 'recommended' : ''}`}
            onClick={() => onSelect(r.id)}
            aria-pressed={selectedId === r.id}
          >
            <div className="card-head">
              <strong>{r.name}</strong>
              {rec ? <span className="badge">★ Recommended</span> : <span className="rank">#{r.rank}</span>}
              <span className="max" style={{ color: riskColor(r.max_level) }}>Worst: {riskLabel(r.max_level)}</span>
            </div>
            {r.summary && <div className="via">via {r.summary}</div>}
            <div className="stats">
              <span><b>{duration(r.duration_s)}</b> total</span>
              <span>{miles(r.distance_mi)}</span>
              <span>Arrive {time(r.arrival)}</span>
            </div>
            <RiskStrip route={r} />
            <div className="levels">
              {RISK.map((lv) => (
                <span key={lv.key} className={m[lv.key] > 0 ? '' : 'zero'} title={`${lv.label} miles`}>
                  <i style={{ background: lv.color }} />{Math.round(m[lv.key])}
                </span>
              ))}
              <span className="avg" title="Distance-weighted average risk (0 = Low … 4 = No Travel)">avg {r.avg_risk.toFixed(2)}</span>
            </div>
            {r.stops.length > 0 && (
              <div className="hos">
                {r.stops.filter((s) => s.type === 'rest').length} rest · {r.stops.filter((s) => s.type === 'break').length} break
                <span> · {duration(r.drive_s)} driving</span>
              </div>
            )}
          </button>
        )
      })}
    </div>
  )
}
