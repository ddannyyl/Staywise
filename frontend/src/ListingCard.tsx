import { useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { api } from './api'
import type { Entry, ListingDetail } from './api'
import { ErrorNotice } from './feedback'
import type { FormError } from './feedback'
import { formProblem } from './formProblem'

const pasteLimit = 100_000
const importLabels: Record<Entry['import_state'], string> = {
  not_requested: 'Import not started',
  running: 'Import in progress',
  succeeded: 'Import finished',
  manual_input_required: 'Paste needed',
  failed: 'Import failed',
}
const inputLabels: Record<NonNullable<Entry['input_source']>, string> = {
  pasted_text: 'Pasted text saved',
  apify_import: 'Import candidates saved',
  fixture: 'Sample input saved',
}

interface TextLoad {
  inputId: string
  text?: string
  error?: FormError
}

export default function ListingCard({
  tripId,
  entry,
  position,
  disabled,
  importing,
  saving,
  onImport,
  onSaveText,
  children,
}: {
  tripId: string
  entry: Entry
  position: number
  disabled: boolean
  importing: boolean
  saving: boolean
  onImport: () => Promise<ListingDetail>
  onSaveText: (text: string) => Promise<ListingDetail>
  children: ReactNode
}) {
  const [pasteOpen, setPasteOpen] = useState(false)
  const [draft, setDraft] = useState<string | null>(null)
  const [loadedText, setLoadedText] = useState<TextLoad | null>(null)
  const [importError, setImportError] = useState<FormError | null>(null)
  const [pasteError, setPasteError] = useState<FormError | null>(null)
  const savedPasteId = entry.input_source === 'pasted_text' ? entry.input_id : null
  const currentText = savedPasteId && loadedText?.inputId === savedPasteId ? loadedText : null
  const loadingText = pasteOpen && Boolean(savedPasteId && !currentText)
  const text = draft ?? currentText?.text ?? ''
  const fieldId = `paste-${entry.listing_id}`

  useEffect(() => {
    if (!pasteOpen || !savedPasteId || currentText) return
    let active = true
    api.getListing(tripId, entry.listing_id).then(
      ({ input }) => {
        if (!active) return
        if (input?.input_id === savedPasteId && input.source === 'pasted_text') {
          setLoadedText({ inputId: savedPasteId, text: input.text })
        } else {
          setLoadedText({ inputId: savedPasteId, error: { message: 'Saved input changed. Reload the trip to see the latest text.' } })
        }
      },
      (problem: unknown) => {
        if (!active) return
        const error = formProblem(problem) ?? { message: 'Reload the trip to see the latest saved text.' }
        setLoadedText({ inputId: savedPasteId, error })
      },
    )
    return () => { active = false }
  }, [currentText, entry.listing_id, pasteOpen, savedPasteId, tripId])

  async function runImport() {
    setImportError(null)
    try {
      await onImport()
    } catch (problem) {
      setImportError(formProblem(problem))
    }
  }

  async function saveText(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (disabled) return
    setPasteError(null)
    const message = !text.trim()
      ? 'Paste some listing text before saving.'
      : [...text].length > pasteLimit
        ? 'Listing text must be 100,000 characters or fewer.'
        : null
    if (message) {
      setPasteError({ message })
      return
    }
    try {
      const { input } = await onSaveText(text)
      if (input?.source === 'pasted_text') {
        setLoadedText({ inputId: input.input_id, text: input.text })
        setDraft(null)
        setImportError(null)
        setPasteOpen(false)
      }
    } catch (problem) {
      setPasteError(formProblem(problem))
    }
  }

  const cleanupFailed = entry.remote_cleanup_state === 'failed'
  const checkActiveImport = entry.import_state === 'running'
  const importLabel = importing ? 'Importing…' : entry.import_state === 'not_requested' ? 'Import listing' : 'Retry import'

  return (
    <article className="listing-card" aria-labelledby={`listing-${entry.listing_id}`}>
      <div className="listing-heading">
        <h3 id={`listing-${entry.listing_id}`}>Listing {position}</h3>
        <span className={`tag ${entry.input_source ? 'tag-saved' : ''}`}>
          {entry.input_source ? inputLabels[entry.input_source] : 'No saved input'}
        </span>
      </div>
      <p className="listing-url">{entry.original_url}</p>
      <p className="import-status" role="status">
        {importing || checkActiveImport ? 'Importing listing…'
          : !entry.input_source ? importLabels[entry.import_state]
          : entry.review_state === 'complete' ? 'Review saved.'
          : 'Next, choose Review facts. Confirm or enter the details, then select Save review.'}
      </p>
      {entry.failure && !(savedPasteId && entry.review_state === 'complete') && <p className="notice notice-warning">{savedPasteId
        ? 'Automatic import failed. You can continue with your saved text.'
        : entry.failure.message}</p>}
      {cleanupFailed && <p className="notice notice-warning">Previous import cleanup needs attention. You can still paste listing text.</p>}
      {checkActiveImport && !importing && <p className="hint">Reload the trip to check the status of this import.</p>}
      <ErrorNotice error={importError} />
      <div className="listing-actions">
        <button
          type="button"
          className="button-secondary"
          onClick={runImport}
          disabled={disabled || checkActiveImport || cleanupFailed}
          aria-label={`${importLabel} ${position}`}
        >
          {importLabel}
        </button>
        <button
          type="button"
          className={!savedPasteId && (entry.failure || cleanupFailed) ? 'button-primary' : 'button-secondary'}
          aria-expanded={pasteOpen}
          aria-controls={`${fieldId}-panel`}
          onClick={() => setPasteOpen(!pasteOpen)}
        >
          {pasteOpen ? 'Hide text' : savedPasteId ? 'Edit saved text' : 'Paste text'}
        </button>
      </div>
      {children}
      <div id={`${fieldId}-panel`} hidden={!pasteOpen}>
        {pasteOpen && (
          <form className="paste-editor" onSubmit={saveText} noValidate>
            <div className="field">
              <label htmlFor={fieldId}>Listing {position} text</label>
              <textarea
                id={fieldId}
                rows={6}
                value={text}
                placeholder="Paste the listing details, rules, and any price shown for your trip."
                aria-describedby={pasteError ? `${fieldId}-hint ${fieldId}-error` : `${fieldId}-hint`}
                aria-invalid={pasteError ? true : undefined}
                disabled={saving}
                onChange={(event) => {
                  const nextText = event.currentTarget.value
                  setDraft(nextText === currentText?.text ? null : nextText)
                  setPasteError(null)
                }}
              />
            </div>
            <p className="hint" id={`${fieldId}-hint`}>
              Up to 100,000 characters. Text is stored with this listing.
            </p>
            {loadingText && <p className="hint" role="status">Loading saved text…</p>}
            <ErrorNotice error={currentText?.error ?? null} />
            {currentText?.error && <button type="button" className="button-quiet" onClick={() => setLoadedText(null)}>Try loading text again</button>}
            {pasteError && <div id={`${fieldId}-error`}><ErrorNotice error={pasteError} /></div>}
            <div className="form-actions">
              <button type="submit" className="button-primary" disabled={disabled || loadingText || draft === null}>
                {saving ? 'Saving…' : 'Save text'}
              </button>
              {draft !== null && <button type="button" className="button-quiet" disabled={saving} onClick={() => {
                setDraft(null)
                setPasteError(null)
              }}>Discard draft</button>}
            </div>
          </form>
        )}
      </div>
    </article>
  )
}
