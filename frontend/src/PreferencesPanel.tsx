import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api } from './api'
import type { Trip } from './api'
import { conceptLabel } from './factFields'
import { ErrorNotice } from './feedback'
import type { FormError } from './feedback'
import { formProblem } from './formProblem'
import type { AmenityOption, PreferencesView, PreferenceSuggestionView } from './reviewTypes'

interface PreferencesProps {
  trip: Trip
  reloads: number
  disabled: boolean
  busy: boolean
  onSaveText: (text: string) => Promise<void>
  onSaveChoices: (catalog: PreferencesView, ids: string[]) => Promise<PreferencesView>
  onSuggest: (catalog: PreferencesView, text: string) => Promise<PreferenceSuggestionView>
}

const preferenceLimit = 4_000

export default function PreferencesPanel({
  trip, reloads, disabled, busy, onSaveText, onSaveChoices, onSuggest,
}: PreferencesProps) {
  const { trip_id: tripId, revision } = trip
  const [reloadCatalog, setReloadCatalog] = useState(0)
  const [loaded, setLoaded] = useState<{ key: string; view?: PreferencesView; error?: FormError }>()
  const [textEdit, setTextEdit] = useState<string | null>(null)
  const [choices, setChoices] = useState<Record<string, boolean>>({})
  const [suggestions, setSuggestions] = useState<{ text: string; result: PreferenceSuggestionView }>()
  const [textError, setTextError] = useState<FormError | null>(null)
  const [amenityError, setAmenityError] = useState<FormError | null>(null)
  const [notice, setNotice] = useState('')
  const key = [tripId, revision, reloads, reloadCatalog].join('/')
  const current = loaded?.key === key ? loaded : undefined
  const catalog = current?.view?.revision === revision ? current.view : undefined
  const savedText = trip.requirements.optional_preferences_text
  const text = textEdit ?? savedText
  const savedIds = new Set(catalog?.valued_amenities)
  const options = new Map(catalog?.amenities.map(({ id, label }) => [id, label === id ? conceptLabel(id) : label]))
  const orphaned = Array.from(savedIds).filter((id) => !options.has(id))
  const pending = Object.entries(choices).filter(([id, checked]) => checked !== savedIds.has(id))
  const additionsBlocked = pending.filter(([id, checked]) => checked && (!catalog?.review_complete || !options.has(id)))
  const suggestionResult = suggestions?.result.revision === revision &&
    suggestions.result.union_revision === catalog?.union_revision && suggestions.text === text
    ? suggestions.result : null

  useEffect(() => {
    let active = true
    api.getPreferences(tripId).then(
      (view) => { if (active) setLoaded({ key, view }) },
      (problem: unknown) => {
        if (!active) return
        setLoaded({ key, error: formProblem(problem) ?? { message: 'Reload the trip to refresh preferences.' } })
      },
    )
    return () => { active = false }
  }, [key, tripId])

  function checked(id: string): boolean {
    return Object.hasOwn(choices, id) ? choices[id] : savedIds.has(id)
  }

  function updateChoice(id: string, next: boolean) {
    setChoices((previous) => {
      const updated = { ...previous, [id]: next }
      if (next === savedIds.has(id)) delete updated[id]
      return updated
    })
    setNotice('')
  }

  function validateText(requireText = false) {
    if (requireText && !text.trim()) throw new Error('Describe what your group likes before asking for matches.')
    if ([...text].length > preferenceLimit) throw new Error('Group preferences must be 4,000 characters or fewer.')
  }

  async function saveText(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (disabled) return
    setTextError(null)
    setNotice('')
    try {
      validateText()
      await onSaveText(text)
      setTextEdit(null)
      setNotice('Group preferences saved.')
    } catch (problem) {
      setTextError(formProblem(problem))
    }
  }

  async function suggest() {
    if (!catalog || disabled || !catalog.review_complete) return
    setTextError(null)
    setNotice('')
    try {
      validateText(true)
      const result = await onSuggest(catalog, text)
      setSuggestions({ text, result })
    } catch (problem) {
      setTextError(formProblem(problem))
    }
  }

  async function saveChoices(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!catalog || disabled || additionsBlocked.length || !pending.length) return
    setAmenityError(null)
    setNotice('')
    try {
      const next = new Set(savedIds)
      for (const [id, selected] of pending) {
        if (selected) next.add(id)
        else next.delete(id)
      }
      const result = await onSaveChoices(catalog, [...next])
      setLoaded({ key, view: result })
      setChoices({})
      setNotice('Valued amenities saved.')
    } catch (problem) {
      setAmenityError(formProblem(problem))
    }
  }

  function option({ id, label }: AmenityOption, prefix = '') {
    return (
      <label key={id} className="check-option">
        <input type="checkbox" checked={checked(id)} disabled={busy || (!catalog?.review_complete && !savedIds.has(id))}
          onChange={(event) => updateChoice(id, event.currentTarget.checked)} />
        {prefix}{label}
      </label>
    )
  }

  return (
    <section className="panel preferences-panel" aria-labelledby="preferences-title">
      <div className="panel-heading">
        <h2 id="preferences-title">Group preferences</h2>
        <p>Choose which amenities matter to your group. Each saved choice counts equally.</p>
      </div>
      <form onSubmit={saveText} noValidate>
        <div className="field">
          <label htmlFor="preference-text">What does your group like? (optional)</label>
          <textarea id="preference-text" rows={3} value={text} disabled={busy}
            onChange={(event) => {
              setTextEdit(event.currentTarget.value)
              setSuggestions(undefined)
              setNotice('')
            }} />
        </div>
        <div className="form-actions">
          <button type="submit" className="button-secondary" disabled={disabled || text === savedText}>Save preference text</button>
          {textEdit !== null && text !== savedText && (
            <button type="button" className="button-quiet" disabled={busy} onClick={() => {
              setTextEdit(null)
              setSuggestions(undefined)
              setTextError(null)
            }}>Reset preference text</button>
          )}
        </div>
        <p className="hint suggestion-disclosure" id="suggestion-disclosure">Finding matches sends your description and the reviewed amenity options to Google Gemini. Google may use content sent through its free service to improve its products.</p>
        <button type="button" className="button-secondary" aria-describedby="suggestion-disclosure"
          disabled={disabled || !catalog?.review_complete || !options.size || !text.trim()} onClick={suggest}>
          Suggest amenity matches
        </button>
        <ErrorNotice error={textError} />
        {suggestionResult?.failure && <p className="notice notice-warning" role="status">{suggestionResult.failure.message} You can choose amenities below.</p>}
      </form>
      {suggestionResult && !suggestionResult.failure && (
        <fieldset className="preference-options" disabled={busy}>
          <legend>Suggested matches</legend>
          {suggestionResult.suggested_amenities.length
            ? <>
              <p className="hint">Review the suggestions and choose which to include before saving valued amenities.</p>
              <div className="option-grid">
                {suggestionResult.suggested_amenities.map((id) => option({ id, label: options.get(id) ?? conceptLabel(id) }, 'Include '))}
              </div>
            </>
            : <p className="hint" role="status">No matches were suggested.</p>}
        </fieldset>
      )}
      <form onSubmit={saveChoices}>
        <h3>Amenities across the shortlist</h3>
        {!current && <p className="hint" role="status">Loading amenities…</p>}
        {current?.error && (
          <>
            <ErrorNotice error={current.error} />
            <button type="button" className="button-secondary" onClick={() => setReloadCatalog((value) => value + 1)}>Retry loading amenities</button>
          </>
        )}
        {current?.view && !catalog && <ErrorNotice error={{ message: 'The saved trip changed. Reload the trip to see the latest amenity options.' }} />}
        {catalog && (
          <>
            {!catalog.review_complete && <p className="hint">Review the current input for every listing before adding amenity choices.</p>}
            {!options.size && <p className="hint">No amenities have been confirmed in the current reviews.</p>}
            <div className="option-grid">
              {[...options].map(([id, label]) => option({ id, label }))}
            </div>
            {orphaned.length > 0 && (
              <fieldset className="preference-options">
                <legend>Previously selected amenities</legend>
                <p className="hint">
                  {catalog.missing_selected_amenities.length
                    ? 'These choices are missing from the current shortlist. They stay selected until you uncheck them and save.'
                    : 'These choices are outside the reviews available so far. They stay selected until you uncheck them and save.'}
                </p>
                <div className="option-grid">
                  {orphaned.map((id) => option({ id, label: conceptLabel(id) }))}
                </div>
              </fieldset>
            )}
            {additionsBlocked.length > 0 && (
              <div className="notice notice-warning">
                <p>Some unsaved choices cannot be added using the current reviews.</p>
                <div className="form-actions">
                  {additionsBlocked.map(([id]) => (
                    <button key={id} type="button" className="button-secondary" disabled={busy}
                      onClick={() => updateChoice(id, false)}>Discard {conceptLabel(id)} choice</button>
                  ))}
                </div>
              </div>
            )}
            <ErrorNotice error={amenityError} />
            <div className="form-actions">
              <button type="submit" className="button-primary"
                disabled={disabled || !pending.length || additionsBlocked.length > 0}>Save valued amenities</button>
            </div>
          </>
        )}
      </form>
      {notice && <p className="success-text" role="status">{notice}</p>}
    </section>
  )
}
