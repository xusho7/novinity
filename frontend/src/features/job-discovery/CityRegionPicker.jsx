import { useEffect, useId, useRef, useState } from 'react'

const catalogPath = '/resume/workflow/discovery/locations'
const TOKYO_PREFECTURE_ID = 1850144

export default function CityRegionPicker({ country, selected, onSelect, request, disabled, mock, demo, useTokyoDefault }) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const [loadCatalog, setLoadCatalog] = useState(!selected && !useTokyoDefault)
  const [query, setQuery] = useState('')
  const [offset, setOffset] = useState(0)
  const [attempt, setAttempt] = useState(0)
  const [places, setPlaces] = useState([])
  const [nextOffset, setNextOffset] = useState(null)
  const [status, setStatus] = useState('loading')
  const trigger = useRef(null)
  const input = useRef(null)
  const options = useRef(null)
  const name = query.trim()

  useEffect(() => {
    const resolvingDefault = useTokyoDefault && !loadCatalog
    if (!loadCatalog && !resolvingDefault) return
    const controller = new AbortController()
    const timer = setTimeout(async () => {
      try {
        const response = await request(demo ? catalogPath + '?demo=true' : catalogPath, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ country, name: resolvingDefault ? 'Tokyo' : name, offset }),
          signal: controller.signal,
        })
        if (mock && response.status === 422 && !name && offset === 0) {
          if (!controller.signal.aborted) setStatus('outdated-mock')
          return
        }
        if (!response.ok) throw new Error('Location request failed')
        const page = await response.json()
        if (controller.signal.aborted) return
        if (!Array.isArray(page.locations) || (page.next_offset !== null &&
            (!Number.isInteger(page.next_offset) || page.next_offset <= offset))) {
          throw new Error('Invalid location page')
        }
        if (resolvingDefault) {
          const prefecture = page.locations.find((place) => place.id === TOKYO_PREFECTURE_ID &&
            typeof place.seal === 'string' && place.seal.length > 0)
          if (prefecture) onSelect({ ...prefecture, label: 'Tokyo Prefecture, Japan' })
          return
        }
        setPlaces((previous) => offset === 0 ? page.locations :
          [...new Map([...previous, ...page.locations].map((place) => [place.id, place])).values()])
        setNextOffset(page.next_offset)
        setStatus('ready')
      } catch {
        if (!controller.signal.aborted && !resolvingDefault) setStatus('error')
      }
    }, name && offset === 0 ? 350 : 0)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [country, demo, name, offset, attempt, request, mock, loadCatalog, onSelect, useTokyoDefault])

  useEffect(() => {
    if (open) input.current?.focus()
  }, [open])

  function choose(place) {
    onSelect(place)
    setOpen(false)
    trigger.current?.focus()
  }

  function handleKey(event) {
    if (event.key === 'Escape' && open) {
      event.preventDefault()
      setOpen(false)
      trigger.current?.focus()
      return
    }
    if (!open || !['ArrowDown', 'ArrowUp'].includes(event.key)) return
    const buttons = [...(options.current?.querySelectorAll('button') ?? [])]
    if (!buttons.length) return
    const current = buttons.indexOf(document.activeElement)
    const next = event.key === 'ArrowDown' ? buttons[current + 1] : buttons[current - 1] ?? input.current
    if (next) {
      event.preventDefault()
      next.focus()
    }
  }

  function filter(value) {
    setQuery(value)
    if (value.trim() === name) return
    setOffset(0)
    setPlaces([])
    setNextOffset(null)
    setStatus('loading')
  }

  return (
    <div className="discovery-location-picker" onKeyDown={handleKey} onBlur={(event) => {
      if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false)
    }}>
      <span id={`${id}-label`}>City or region</span>
      <button ref={trigger} id="discovery-location" type="button" className="resume-secondary discovery-location-trigger"
        disabled={disabled} aria-expanded={open} aria-controls={open ? `${id}-options` : undefined}
        aria-labelledby={`${id}-label ${id}-value`} onClick={() => {
          setLoadCatalog(true)
          setOpen(!open)
        }}>
        <span id={`${id}-value`}>{selected?.label ?? 'Choose a city or region'}</span> <span aria-hidden="true">▾</span>
      </button>
      {open && (
        <div id={`${id}-options`} className="discovery-location-options">
          <label htmlFor={`${id}-filter`}>Search cities or regions</label>
          <input ref={input} id={`${id}-filter`} type="search" maxLength={80} value={query}
            onChange={(event) => filter(event.target.value)}
            onKeyDown={(event) => { if (event.key === 'Enter') event.preventDefault() }} />
          {places.length > 0 && <ul ref={options} aria-label="Available cities and regions">
            {places.map((place) => (
              <li key={place.id}>
                <button type="button" className="resume-secondary" aria-pressed={place.id === selected?.id}
                  onClick={() => choose(place)}>{place.label}</button>
              </li>
            ))}
          </ul>}
          {status === 'loading' && <p role="status">Loading locations…</p>}
          {status === 'ready' && places.length === 0 && (
            <p role="status">{nextOffset !== null ? 'No cities or regions on this page.' : 'No cities or regions found. Try another search.'}</p>
          )}
          {(status === 'error' || status === 'outdated-mock') && (
            <>
              <p role="alert">{status === 'outdated-mock'
                ? 'The mock backend may be out of date. Restart it, then retry locations.'
                : 'Could not load locations. Try again.'}</p>
              <button type="button" className="resume-secondary" onClick={() => {
                setStatus('loading')
                setAttempt((value) => value + 1)
              }}>Retry locations</button>
            </>
          )}
          {(status === 'ready' || status === 'loading') && nextOffset !== null && (
            <button type="button" className="resume-secondary" disabled={status === 'loading'} onClick={() => {
              setStatus('loading')
              setOffset(nextOffset)
            }}>More locations</button>
          )}
        </div>
      )}
    </div>
  )
}
