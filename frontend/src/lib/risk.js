// Shared risk vocabulary — mirrors backend/routing/risk.py.
export const RISK = [
  { key: 'low', label: 'Low', color: '#2f9e5b' },
  { key: 'moderate', label: 'Moderate', color: '#e0b000' },
  { key: 'high', label: 'High', color: '#f07a14' },
  { key: 'severe', label: 'Severe', color: '#d42f2f' },
  { key: 'no_travel', label: 'No Travel', color: '#6b21a8' },
]
export const UNKNOWN_COLOR = '#9aa0a6'

export const riskColor = (level) => (level == null ? UNKNOWN_COLOR : RISK[level].color)
export const riskLabel = (level) => (level == null ? 'Unknown' : RISK[level].label)

// MapLibre expression: colour a feature by its integer "level" property.
export const levelColorExpr = [
  'match', ['coalesce', ['get', 'level'], -1],
  0, RISK[0].color, 1, RISK[1].color, 2, RISK[2].color, 3, RISK[3].color, 4, RISK[4].color,
  UNKNOWN_COLOR,
]

// WMO weather codes → short words for popups.
const WMO = {
  0: 'Clear', 1: 'Mostly clear', 2: 'Partly cloudy', 3: 'Overcast', 45: 'Fog', 48: 'Rime fog',
  51: 'Light drizzle', 53: 'Drizzle', 55: 'Heavy drizzle', 56: 'Freezing drizzle', 57: 'Freezing drizzle',
  61: 'Light rain', 63: 'Rain', 65: 'Heavy rain', 66: 'Freezing rain', 67: 'Freezing rain',
  71: 'Light snow', 73: 'Snow', 75: 'Heavy snow', 77: 'Snow grains', 80: 'Rain showers',
  81: 'Rain showers', 82: 'Violent showers', 85: 'Snow showers', 86: 'Heavy snow showers',
  95: 'Thunderstorm', 96: 'Thunderstorm + hail', 99: 'Thunderstorm + hail',
}
export const weatherWord = (code) => WMO[code] ?? ''
