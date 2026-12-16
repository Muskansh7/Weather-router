import { useEffect, useId, useRef, useState } from 'react'
import { geocode } from '../lib/api'

/** Text input with debounced geocoding suggestions (keyboard accessible). */
export default function PlaceInput({ label, value, onChange, placeholder }) {
  const [text, setText] = useState(value?.label || '')
  const [results, setResults] = useState([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const [loading, setLoading] = useState(false)
  const listId = useId()
  const abortRef = useRef(null)

  // Keep the text in sync when the parent changes the value (e.g. swap), without an effect.
  const [prevValue, setPrevValue] = useState(value)
  if (value !== prevValue) {
    setPrevValue(value)
    setText(value?.label || '')
  }

  useEffect(() => {
    if (!open || text.trim().length < 3 || text === value?.label) return
    const t = setTimeout(async () => {
      abortRef.current?.abort()
      const ctrl = new AbortController()
      abortRef.current = ctrl
      setLoading(true)
      try {
        const data = await geocode(text, ctrl.signal)
        setResults(data.results)
        setActive(data.results.length ? 0 : -1)
      } catch (e) {
        if (e.name !== 'AbortError') setResults([])
      } finally {
        setLoading(false)
      }
    }, 280)
    return () => clearTimeout(t)
  }, [text, open, value])

  const choose = (r) => {
    onChange(r)
    setText(r.label)
    setOpen(false)
    setResults([])
  }

  const onKeyDown = (e) => {
    if (!open || !results.length) return
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive((a) => (a + 1) % results.length) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((a) => (a - 1 + results.length) % results.length) }
    else if (e.key === 'Enter' && active >= 0) { e.preventDefault(); choose(results[active]) }
    else if (e.key === 'Escape') setOpen(false)
  }

  return (
    <label className="field place">
      <span>{label}</span>
      <input
        value={text}
        placeholder={placeholder}
        role="combobox"
        aria-expanded={open && results.length > 0}
        aria-controls={listId}
        aria-autocomplete="list"
        onChange={(e) => { setText(e.target.value); setOpen(true); if (value) onChange(null) }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onKeyDown={onKeyDown}
      />
      {loading && <i className="spinner small" aria-hidden />}
      {open && results.length > 0 && (
        <ul className="suggestions" id={listId} role="listbox">
          {results.map((r, i) => (
            <li
              key={`${r.lon},${r.lat},${i}`}
              role="option"
              aria-selected={i === active}
              className={i === active ? 'active' : ''}
              onMouseDown={(e) => { e.preventDefault(); choose(r) }}
            >
              {r.label}
            </li>
          ))}
        </ul>
      )}
    </label>
  )
}
