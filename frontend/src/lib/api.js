async function request(url, options = {}) {
  const res = await fetch(url, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
  })
  let body = null
  try {
    body = await res.json()
  } catch {
    /* non-JSON error page */
  }
  if (!res.ok) throw new Error(body?.error || `Request failed (${res.status})`)
  return body
}

export const geocode = (q, signal) => request(`/api/geocode?q=${encodeURIComponent(q)}`, { signal })

export const planTrip = (payload) => request('/api/plan', { method: 'POST', body: JSON.stringify(payload) })

export const fetchHeatmap = (lines, loadLbs) =>
  request('/api/heatmap', { method: 'POST', body: JSON.stringify({ lines, load_lbs: loadLbs }) })
