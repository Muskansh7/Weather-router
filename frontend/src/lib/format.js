export function duration(seconds) {
  const m = Math.round(seconds / 60)
  const h = Math.floor(m / 60)
  const d = Math.floor(h / 24)
  if (d >= 1) return `${d}d ${h % 24}h ${String(m % 60).padStart(2, '0')}m`
  return `${h}h ${String(m % 60).padStart(2, '0')}m`
}

const dtFmt = new Intl.DateTimeFormat(undefined, { weekday: 'short', hour: 'numeric', minute: '2-digit' })
const dayFmt = new Intl.DateTimeFormat(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })

export const time = (iso) => dtFmt.format(new Date(iso))
export const dateTime = (iso) => dayFmt.format(new Date(iso))
export const miles = (n) => `${Math.round(n).toLocaleString()} mi`
export const lbs = (n) => `${Math.round(n).toLocaleString()} lb`

// Value for <input type="datetime-local"> at the next whole hour, local time.
export function nextHourLocal() {
  const d = new Date()
  d.setMinutes(0, 0, 0)
  d.setHours(d.getHours() + 1)
  const pad = (x) => String(x).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:00`
}
