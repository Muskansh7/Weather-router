import { useState } from 'react'
import { nextHourLocal } from '../lib/format'
import PlaceInput from './PlaceInput'

const INTERVALS = [10, 25, 50]

export default function PlannerForm({ onSubmit, loading }) {
  const [origin, setOrigin] = useState(null)
  const [destination, setDestination] = useState(null)
  const [departure, setDeparture] = useState(nextHourLocal)
  const [load, setLoad] = useState(38000)
  const [interval, setInterval] = useState(25)
  const [hos, setHos] = useState(true)
  const [error, setError] = useState('')

  const submit = (e) => {
    e.preventDefault()
    if (!origin || !destination) return setError('Pick an origin and destination from the suggestions.')
    const dep = new Date(departure)
    if (Number.isNaN(dep.getTime())) return setError('Enter a valid departure time.')
    if (load < 0 || load > 80000) return setError('Load must be between 0 and 80,000 lb.')
    setError('')
    onSubmit({
      origin,
      destination,
      departure: dep.toISOString(),
      load_lbs: Number(load),
      interval_mi: interval,
      hos_enabled: hos,
    })
  }

  const swap = () => { setOrigin(destination); setDestination(origin) }

  return (
    <form className="planner" onSubmit={submit} noValidate>
      <div className="od">
        <PlaceInput label="Origin" value={origin} onChange={setOrigin} placeholder="e.g. Chicago, IL" />
        <button type="button" className="swap" onClick={swap} title="Swap origin and destination" aria-label="Swap origin and destination">⇅</button>
        <PlaceInput label="Destination" value={destination} onChange={setDestination} placeholder="e.g. Denver, CO" />
      </div>
      <div className="row">
        <label className="field">
          <span>Departure</span>
          <input type="datetime-local" value={departure} onChange={(e) => setDeparture(e.target.value)} />
        </label>
        <label className="field">
          <span>Load weight (lb)</span>
          <input type="number" min="0" max="80000" step="500" value={load} onChange={(e) => setLoad(e.target.value)} />
        </label>
      </div>
      <div className="row">
        <div className="field">
          <span>Weather checkpoints every</span>
          <div className="segmented" role="radiogroup" aria-label="Checkpoint interval">
            {INTERVALS.map((v) => (
              <button type="button" key={v} role="radio" aria-checked={interval === v} className={interval === v ? 'on' : ''} onClick={() => setInterval(v)}>
                {v} mi
              </button>
            ))}
          </div>
        </div>
        <label className="toggle" title="Insert the FMCSA 30-min break (after 8h driving) and 10-hour rest (after 11h) into ETAs">
          <input type="checkbox" checked={hos} onChange={(e) => setHos(e.target.checked)} />
          <span>Hours-of-service stops</span>
        </label>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      <button className="primary" type="submit" disabled={loading}>
        {loading ? <><i className="spinner" aria-hidden /> Checking routes &amp; weather…</> : 'Find safest route'}
      </button>
    </form>
  )
}
