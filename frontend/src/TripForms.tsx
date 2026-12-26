import { useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { ErrorNotice } from './feedback'
import { fieldIssue, formProblem } from './formProblem'
import type { FormError } from './feedback'
import type { Entry, Issue, Requirements } from './api'
import QuoteContext from './QuoteContext'

type RequirementField = Exclude<keyof Requirements, 'optional_preferences_text' | 'target_destination' | 'target_driving_minutes'>
type Draft = Record<RequirementField, string>

const countLimit = 2_147_483_647
const defaults: Draft = {
  check_in: '',
  check_out: '',
  guests: '1',
  pets: '0',
  total_budget: '',
  currency: 'CAD',
  min_bedrooms: '0',
  min_beds: '0',
}

const countFields = [
  { name: 'guests', label: 'Human guests', min: 1 },
  { name: 'pets', label: 'Pets', min: 0 },
  { name: 'min_bedrooms', label: 'Minimum bedrooms', min: 0 },
  { name: 'min_beds', label: 'Minimum beds', min: 0 },
] as const

function validateRequirements(draft: Draft): Issue[] {
  const issues: Issue[] = []
  for (const [field, label] of [['check_in', 'a check-in date'], ['check_out', 'a checkout date']] as const) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(draft[field]) || !Number.isFinite(Date.parse(draft[field]))) {
      issues.push({ field, message: `Enter ${label}.` })
    }
  }
  if (issues.length === 0 && draft.check_out <= draft.check_in) {
    issues.push({ field: 'check_out', message: 'Checkout must be after check-in.' })
  }
  for (const { name, label, min } of countFields) {
    if (!/^\d+$/.test(draft[name]) || Number(draft[name]) < min || Number(draft[name]) > countLimit) {
      issues.push({ field: name, message: `${label} must be a whole number from ${min} to ${countLimit.toLocaleString()}.` })
    }
  }
  const amount = draft.total_budget.trim()
  if (!/^\+?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(amount) || !/[1-9]/.test(amount.split(/e/i)[0])) {
    issues.push({ field: 'total_budget', message: 'Enter a trip budget greater than zero.' })
  }
  if (!/^[a-z]{3}$/i.test(draft.currency.trim())) {
    issues.push({ field: 'currency', message: 'Enter a three-letter currency code such as CAD.' })
  }
  return issues
}

function draftFromRequirements(requirements: Requirements): Draft {
  return {
    check_in: requirements.check_in,
    check_out: requirements.check_out,
    guests: String(requirements.guests),
    pets: String(requirements.pets),
    total_budget: requirements.total_budget,
    currency: requirements.currency,
    min_bedrooms: String(requirements.min_bedrooms),
    min_beds: String(requirements.min_beds),
  }
}

function toRequirements(draft: Draft): Requirements {
  return {
    check_in: draft.check_in,
    check_out: draft.check_out,
    guests: Number(draft.guests),
    pets: Number(draft.pets),
    total_budget: draft.total_budget.trim(),
    currency: draft.currency.trim().toUpperCase(),
    min_bedrooms: Number(draft.min_bedrooms),
    min_beds: Number(draft.min_beds),
    target_destination: null,
    target_driving_minutes: null,
    optional_preferences_text: '',
  }
}

function Field({ name, label, error, children }: {
  name: string
  label: string
  error?: string
  children: ReactNode
}) {
  return (
    <div className="field">
      <label htmlFor={name}>{label}</label>
      {children}
      {error && <small id={`${name}-error`} className="field-error">{error}</small>}
    </div>
  )
}

export function RequirementsForm({
  requirements,
  busy,
  disabled,
  onSave,
}: {
  requirements?: Requirements
  busy: boolean
  disabled: boolean
  onSave: (value: Requirements, changes: Partial<Requirements>) => Promise<void>
}) {
  const [edits, setEdits] = useState<Partial<Draft>>({})
  const [error, setError] = useState<FormError | null>(null)
  const [saved, setSaved] = useState(false)
  const baseline = requirements ? draftFromRequirements(requirements) : defaults
  const draft = { ...baseline, ...edits }
  const changed = (Object.keys(edits) as RequirementField[]).filter((name) => draft[name] !== baseline[name])

  function control(name: RequirementField) {
    const issue = fieldIssue(error, name)
    return {
      id: name,
      value: draft[name],
      'aria-invalid': issue ? true : undefined,
      'aria-describedby': issue ? `${name}-error` : undefined,
      onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
        const value = event.currentTarget.value
        setEdits((previous) => {
          const next = { ...previous, [name]: value }
          if (value === baseline[name]) delete next[name]
          return next
        })
        setSaved(false)
      },
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (disabled) return
    const issues = validateRequirements(draft)
    if (issues.length) {
      setError({ message: 'Check the trip requirements below.', issues })
      return
    }

    const values = toRequirements(draft)
    const changes: Partial<Requirements> = Object.fromEntries(changed.map((field) => [field, values[field]]))
    setError(null)
    setSaved(false)
    try {
      await onSave(values, changes)
      setEdits({})
      setSaved(true)
    } catch (problem) {
      setError(formProblem(problem))
    }
  }

  return (
    <section className="panel" aria-labelledby="requirements-title" id="requirements">
      <div className="panel-heading">
        <h2 id="requirements-title">Trip requirements</h2>
        <p>Set the dates, group size, and budget for the whole stay.</p>
      </div>
      <form onSubmit={save} noValidate>
        <ErrorNotice error={error && { message: error.message, issues: error.issues?.filter((issue) => !Object.hasOwn(defaults, issue.field)) }} />
        <fieldset disabled={busy}>
          <div className="field-grid">
            <Field name="check_in" label="Check-in" error={fieldIssue(error, 'check_in')}>
              <input {...control('check_in')} type="date" required />
            </Field>
            <Field name="check_out" label="Checkout" error={fieldIssue(error, 'check_out')}>
              <input {...control('check_out')} type="date" required />
            </Field>
            {countFields.slice(0, 2).map(({ name, label, min }) => (
              <Field key={name} name={name} label={label} error={fieldIssue(error, name)}>
                <input {...control(name)} type="number" min={min} max={countLimit} step="1" required />
              </Field>
            ))}
            <Field name="total_budget" label="Total trip budget" error={fieldIssue(error, 'total_budget')}>
              <input {...control('total_budget')} inputMode="decimal" placeholder="e.g. 600.00" required />
            </Field>
            <Field name="currency" label="Currency code" error={fieldIssue(error, 'currency')}>
              <input {...control('currency')} autoCapitalize="characters" spellCheck={false} required />
            </Field>
            {countFields.slice(2).map(({ name, label, min }) => (
              <Field key={name} name={name} label={label} error={fieldIssue(error, name)}>
                <input {...control(name)} type="number" min={min} max={countLimit} step="1" required />
              </Field>
            ))}
          </div>
          <p className="hint sleeping-hint">Use 0 for either sleeping requirement if you have no minimum.</p>
        </fieldset>
        <div className="form-actions">
          <button type="submit" className="button-primary" disabled={disabled || Boolean(requirements && !changed.length)}>
            {busy ? 'Saving…' : requirements ? 'Save requirements' : 'Create trip'}
          </button>
          {requirements && changed.length > 0 && (
            <button type="button" className="button-quiet" disabled={busy} onClick={() => {
              setEdits({})
              setError(null)
            }}>Reset edits</button>
          )}
          {saved && <span className="success-text" role="status">Requirements saved.</span>}
        </div>
      </form>
    </section>
  )
}

const minListings = 2
const maxListings = 10
const airbnbHosts = new Set(['airbnb.com', 'www.airbnb.com', 'airbnb.ca', 'www.airbnb.ca'])

interface UrlRow {
  id: string
  url: string
}

const emptyRows: UrlRow[] = [{ id: 'first', url: '' }, { id: 'second', url: '' }]

function roomId(value: string): string | undefined {
  if ([...value].length > 2048 || /[\s\\]/.test(value) || [...value].some((char) => char.charCodeAt(0) < 32)) {
    return
  }
  const match = /^([a-z]+):\/\/([^/?#]+)\/rooms\/([0-9]+)\/?(?:[?#].*)?$/i.exec(value)
  if (match?.[1].toLowerCase() !== 'https' || !airbnbHosts.has(match[2].toLowerCase())) return
  // Check the path separately so a matching query cannot mask a capitalized path.
  const path = value.slice(match[1].length + 3 + match[2].length)
  if (!path.startsWith('/rooms/')) return
  return match[3].replace(/^0+/, '') || undefined
}

function validateUrls(rows: UrlRow[]) {
  const seen = new Map<string, number>()
  const issues: Issue[] = []
  rows.forEach(({ id, url }, index) => {
    const field = `url-${id}`
    const room = roomId(url.trim())
    if (!room) {
      issues.push({ field, message: 'Enter an HTTPS Airbnb .com or .ca room URL, up to 2,048 characters.' })
      return
    }
    const duplicate = seen.get(room)
    if (duplicate !== undefined) {
      issues.push({ field, message: `This room is already in listing ${duplicate + 1}.` })
    } else {
      seen.set(room, index)
    }
  })
  return issues
}

export function ShortlistForm({ entries, requirements, hasTrip, busy, disabled, onSave }: {
  requirements?: Requirements
  entries: Entry[]
  hasTrip: boolean
  busy: boolean
  disabled: boolean
  onSave: (urls: string[]) => Promise<void>
}) {
  const nextRowId = useRef(1)
  const [values, setValues] = useState<UrlRow[] | null>(null)
  const [error, setError] = useState<FormError | null>(null)
  const [saved, setSaved] = useState(false)
  const rows = values ?? (entries.length
    ? entries.map((entry) => ({ id: entry.listing_id, url: entry.original_url }))
    : emptyRows)
  const urls = rows.map((row) => row.url.trim())
  const changed = urls.length !== entries.length || urls.some((url, index) => url !== entries[index]?.original_url)

  function edit(rows: UrlRow[]) {
    setValues(rows)
    setSaved(false)
    setError(null)
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (disabled || !hasTrip) return
    const issues = validateUrls(rows)
    if (issues.length) {
      setError({ message: 'Check the listing URLs below.', issues })
      return
    }
    setError(null)
    setSaved(false)
    try {
      await onSave(urls)
      setValues(null)
      setSaved(true)
    } catch (problem) {
      setError(formProblem(problem))
    }
  }

  return (
    <section className="panel" aria-labelledby="shortlist-title" id="shortlist">
      <div className="panel-heading">
        <h2 id="shortlist-title">Airbnb shortlist</h2>
        <p id="url-rules">Add 2–10 Airbnb room URLs from airbnb.com or airbnb.ca.</p>
        {hasTrip && !entries.length && (
          <p>Paste a different link in each of the two fields below, then select <strong>Save shortlist</strong>. If an import fails, choose <strong>Paste text</strong> on that listing.</p>
        )}
      </div>
      <form onSubmit={save} noValidate>
        <ErrorNotice error={error && { message: error.message, issues: error.issues?.filter((issue) => !issue.field.startsWith('url-')) }} />
        <fieldset disabled={!hasTrip || busy}>
          <div className="url-list">
            {rows.map((row, index) => {
              const name = `url-${row.id}`
              const errorMessage = fieldIssue(error, name)
              return (
                <div className="url-row" key={row.id}>
                  <Field name={name} label={`Listing ${index + 1} URL`} error={errorMessage}>
                    <input
                      id={name}
                      name={name}
                      type="url"
                      autoComplete="off"
                      spellCheck={false}
                      aria-invalid={errorMessage ? true : undefined}
                      aria-describedby={errorMessage ? `url-rules ${name}-error` : 'url-rules'}
                      value={row.url}
                      onChange={(event) => edit(rows.map((item) => item.id === row.id ? { ...item, url: event.target.value } : item))}
                      placeholder="https://www.airbnb.com/rooms/123456"
                      required
                    />
                    {requirements && row.url && <QuoteContext url={row.url} requirements={requirements} />}
                  </Field>
                  <button
                    type="button"
                    className="button-quiet"
                    aria-label={`Remove listing ${index + 1} URL`}
                    onClick={() => edit(rows.filter((item) => item.id !== row.id))}
                    disabled={rows.length <= minListings}
                  >
                    Remove
                  </button>
                </div>
              )
            })}
          </div>
          <button
            type="button"
            className="button-quiet add-url"
            onClick={() => edit([...rows, { id: `row-${nextRowId.current++}`, url: '' }])}
            disabled={rows.length >= maxListings}
          >
            <span aria-hidden="true">+</span> Add listing URL
          </button>
          {values && <button type="button" className="button-quiet" onClick={() => {
            setValues(null)
            setError(null)
          }}>Reset URL edits</button>}
        </fieldset>
        <div className="form-actions">
          <button type="submit" className="button-primary" disabled={disabled || !hasTrip || !changed}>
            {busy ? 'Saving…' : 'Save shortlist'}
          </button>
          {saved && <span className="success-text" role="status">Shortlist saved.</span>}
          {!hasTrip && <span className="hint">Create a trip to save listings.</span>}
        </div>
      </form>
    </section>
  )
}
