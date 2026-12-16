import { time } from '../lib/format'
import { riskColor, riskLabel } from '../lib/risk'

export default function CheckpointTable({ route, onFocus }) {
  return (
    <div className="checkpoints">
      <h3>{route.name} checkpoints <small>({route.checkpoints.length})</small></h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>Mile</th><th>ETA</th><th>Wind</th><th>Rain</th><th>Snow</th><th>Risk</th></tr>
          </thead>
          <tbody>
            {route.checkpoints.map((c, i) => {
              const w = c.weather
              const lvl = c.risk?.level
              return (
                <tr key={i} onClick={() => onFocus(c)} tabIndex={0} onKeyDown={(e) => e.key === 'Enter' && onFocus(c)}>
                  <td>{Math.round(c.mile)}</td>
                  <td>{time(c.eta)}</td>
                  <td className={c.risk?.wind ? 'hot' : ''}>{w ? `${Math.round(w.wind_mph)}` : '—'}</td>
                  <td className={c.risk?.rain ? 'hot' : ''}>{w ? w.rain_in_hr.toFixed(2) : '—'}</td>
                  <td className={c.risk?.snow ? 'hot' : ''}>{w ? w.snow_in_hr.toFixed(2) : '—'}</td>
                  <td>
                    <span className="pill" style={{ background: riskColor(lvl) }}>{riskLabel(lvl)}</span>
                    {c.risk?.load_escalated && <span className="load-flag" title="Raised by the load-weight rule">⚖</span>}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="units">Wind mph · rain &amp; snow in/hr · ⚖ = raised by load rule</p>
    </div>
  )
}
