import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api } from './api'
import type { Entry, ListingDetail, Requirements } from './api'
import QuoteContext from './QuoteContext'
import { ErrorNotice } from './feedback'
import type { FormError } from './feedback'
import { formProblem } from './formProblem'
import FactEditor, { FactSummary } from './FactEditor'
import { factSections, fieldForPath, newEdit, observationAt, prepareEdit, reviewFields } from './factFields'
import type { EditDraft, FactField, Observation } from './factFields'
import type { ExtractionView, ReviewChoices, ReviewView } from './reviewTypes'

interface SourceData {
  key: string
  detail: ListingDetail | null
  extraction: ExtractionView | null
  errors: FormError[]
}

interface Changes {
  inputId: string | null
  snapshotRevision: number | null
  draftId: string | null
  confirmed: string[]
  edits: Record<string, EditDraft>
}

interface ListingReviewProps {
  requirements?: Requirements
  tripId: string
  revision: number
  reloads: number
  entry: Entry
  position: number
  disabled: boolean
  busy: boolean
  extracting: boolean
  onExtract: () => Promise<ExtractionView>
  onSave: (choices: ReviewChoices) => Promise<ReviewView>
}

const extractionLabels: Record<ExtractionView['extraction_state'], string> = {
  not_requested: 'Extraction has not been requested.',
  running: 'An extraction attempt is running. Refresh review to check its status.',
  succeeded: 'Extraction produced a draft.',
  failed: 'Extraction failed.',
  blocked: 'Extraction is unavailable.',
}

function observed(fact: Observation | undefined): fact is Observation {
  return Boolean(fact && (fact.state !== 'unknown' || fact.source))
}

export default function ListingReview({
  tripId, revision, reloads, entry, position, disabled, busy, extracting, onExtract, onSave, requirements,
}: ListingReviewProps) {
  const [open, setOpen] = useState(false)
  const [readCount, setReadCount] = useState(0)
  const [loadedSource, setLoadedSource] = useState<SourceData | null>(null)
  const [loadedReview, setLoadedReview] = useState<{ key: string; review?: ReviewView; error?: FormError }>()
  const [changes, setChanges] = useState<Changes | null>(null)
  const [error, setError] = useState<FormError | null>(null)
  const [notice, setNotice] = useState('')
  const [expanded, setExpanded] = useState<string[]>([])
  const { listing_id: listingId, input_id: inputId, input_revision: inputRevision, input_source: source } = entry
  const sourceKey = [tripId, listingId, inputId, reloads, readCount].join('/')
  const reviewKey = sourceKey + '/' + revision
  const currentSource = loadedSource?.key === sourceKey ? loadedSource : null
  const currentReview = loadedReview?.key === reviewKey ? loadedReview : null
  const loaded = Boolean(currentSource && currentReview)
  const review = currentReview?.review?.input_id === inputId ? currentReview?.review : null
  const detail = currentSource?.detail?.input?.input_id === inputId ? currentSource?.detail : null
  const extraction = currentSource?.extraction?.is_current_input && currentSource.extraction.input_id === inputId
    ? currentSource.extraction : null
  const snapshot = review?.snapshot ?? null
  const candidate = extraction?.draft?.facts ?? detail?.imported_facts ?? null
  const draftId = extraction?.draft_attempt_id ?? null
  const snapshotRevision = snapshot?.snapshot_revision ?? null
  const basis = { inputId, snapshotRevision, draftId }
  const edits = changes?.edits ?? {}
  const confirmed = changes?.confirmed ?? []
  const hasChanges = Object.keys(edits).length > 0 || confirmed.length > 0
  const changedSource = changes && (changes.inputId !== inputId || (confirmed.length > 0 && changes.draftId !== draftId))
  const needsRebase = review && hasChanges && changes && (changedSource || changes.snapshotRevision !== snapshotRevision)
  const needsTripReload = Boolean(currentReview?.review && currentReview.review.revision !== revision)
    || (currentSource?.detail?.revision ?? revision) > revision
    || (currentSource?.extraction?.revision ?? revision) > revision
  const fieldId = 'review-' + listingId
  const fields = reviewFields(candidate, snapshot, Object.keys(edits))
  const hasSavedFacts = review?.review_state === 'complete' && fields.some(({ path }) => {
    const fact = observationAt(snapshot, path)
    return fact && fact.state !== 'unknown'
  })
  const [unknownBasis, setUnknownBasis] = useState('')
  const unknownKey = [reviewKey, draftId].join('/')
  const allowEmpty = review?.review_state !== 'complete' && unknownBasis === unknownKey

  useEffect(() => {
    if (!open || inputRevision === null) return
    let active = true
    const load = async () => {
      const [detailResult, extractionResult] = await Promise.allSettled([
        api.getListing(tripId, listingId),
        source === 'pasted_text' ? api.getExtraction(tripId, listingId, inputRevision) : Promise.resolve(null),
      ])
      if (!active) return
      const errors = [detailResult, extractionResult].flatMap((result) =>
        result.status === 'rejected' ? [formProblem(result.reason) ?? { message: 'Reload the trip and refresh this review.' }] : [],
      )
      setLoadedSource({
        key: sourceKey,
        detail: detailResult.status === 'fulfilled' ? detailResult.value : null,
        extraction: extractionResult.status === 'fulfilled' ? extractionResult.value : null,
        errors,
      })
    }
    void load()
    return () => { active = false }
  }, [open, inputRevision, listingId, source, sourceKey, tripId])

  useEffect(() => {
    if (!open || inputRevision === null) return
    let active = true
    api.getFacts(tripId, listingId).then(
      (review) => { if (active) setLoadedReview({ key: reviewKey, review }) },
      (problem: unknown) => {
        if (active) {
          setLoadedReview({ key: reviewKey, error: formProblem(problem) ?? { message: 'Reload the trip and refresh this review.' } })
        }
      },
    )
    return () => { active = false }
  }, [inputRevision, listingId, open, reviewKey, tripId])

  function editFact(path: string, edit: EditDraft) {
    setChanges({ ...(hasChanges && changes ? changes : basis), edits: { ...edits, [path]: edit }, confirmed: confirmed.filter((item) => item !== path) })
    setNotice('')
  }

  function discardEdit(path: string) {
    const next = { ...edits }
    delete next[path]
    setChanges({ ...(changes ?? basis), edits: next, confirmed })
  }

  function toggleConfirmation(path: string, selected: boolean) {
    setChanges({
      ...(hasChanges && changes ? changes : basis),
      edits,
      confirmed: selected ? [...confirmed, path] : confirmed.filter((item) => item !== path),
    })
    setNotice('')
  }

  async function extract() {
    setError(null)
    setNotice('')
    try {
      const result = await onExtract()
      setLoadedSource((previous) => previous?.key === sourceKey ? { ...previous, extraction: result } : previous)
    } catch (problem) {
      setError(formProblem(problem))
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!hasChanges && !allowEmpty) return
    if (!review || !loaded || disabled || needsRebase || needsTripReload) return
    setError(null)
    setNotice('')
    try {
      const editsToSave = Object.fromEntries(fields.flatMap((field) => {
        const edit = edits[field.path]
        return edit ? [[field.path, prepareEdit(field, edit)]] : []
      }))
      const result = await onSave({
        ...(confirmed.length > 0 && draftId ? { draft_attempt_id: draftId } : {}),
        confirm_paths: confirmed,
        edits: editsToSave,
      })
      setLoadedReview({ key: reviewKey, review: result })
      setChanges(null)
      setNotice(hasChanges ? 'Review changes saved.' : 'Review saved with all facts unknown.')
      setUnknownBasis('')
    } catch (problem) {
      setError(formProblem(problem))
    }
  }

  function addArrangement() {
    const paths = new Set(fields.map((field) => field.path))
    let index = 0
    while (paths.has('sleeping_arrangements.' + index)) index++
    if (index >= 500) return
    const field = fieldForPath('sleeping_arrangements.' + index)
    if (field) editFact(field.path, newEdit(field))
  }

  function renderField(field: FactField) {
    const { path, label } = field
    const proposed = observationAt(candidate, path)
    const saved = observationAt(snapshot, path)
    const edit = edits[path]
    const editable = !needsRebase && !needsTripReload
    return (
      <div className="review-fact" key={path}>
        <h4>{label}</h4>
        {observed(saved) && <FactSummary observation={saved} kind={review?.review_state === 'stale' ? 'Prior review' : 'Saved'} />}
        {observed(proposed) && <FactSummary observation={proposed} kind="Proposed" />}
        {!observed(saved) && !observed(proposed) && <p className="hint">Unknown</p>}
        {edit ? (
          <>
            <FactEditor field={field} edit={edit} onEdit={(value) => editFact(path, value)} />
            <button type="button" className="button-quiet" onClick={() => discardEdit(path)}>Discard {label.toLowerCase()} edit</button>
          </>
        ) : (
          <div className="fact-actions">
            {proposed?.source === source && proposed.input_id === inputId && proposed.evidence_text && (
              <label className="check-option">
                <input
                  type="checkbox"
                  checked={confirmed.includes(path)}
                  disabled={!editable}
                  onChange={(event) => toggleConfirmation(path, event.currentTarget.checked)}
                />
                Confirm {label.toLowerCase()} from source
              </label>
            )}
            <button
              type="button"
              className="button-quiet"
              disabled={!editable}
              onClick={() => editFact(path, newEdit(field, observed(saved) && review?.review_state === 'complete'
                ? saved : observed(proposed) ? proposed : undefined))}
            >Edit {label.toLowerCase()}</button>
          </div>
        )}
      </div>
    )
  }

  const failure = extraction?.attempt?.failure
  const extractionState = extraction?.extraction_state ?? entry.extraction_state
  return (
    <section className="listing-review" aria-label={'Listing ' + position + ' review'}>
      {inputId ? (
        <button
          type="button"
          className={open || entry.review_state === 'complete' ? 'button-secondary' : 'button-primary'}
          aria-expanded={open}
          aria-controls={fieldId}
          onClick={() => setOpen(!open)}
        >{open ? 'Hide review' : entry.review_state === 'complete' ? 'View reviewed facts' : 'Review facts'}</button>
      ) : <p className="hint">Save input to review listing facts.</p>}
      {hasChanges && !open && <p className="hint">Unsaved review edits</p>}
      <div id={fieldId} hidden={!open || !inputId}>
        {open && inputId && (
          <>
            {!loaded && <p className="hint" role="status">Loading review…</p>}
            {currentSource?.errors.map((item, index) => <ErrorNotice key={index} error={item} />)}
            <ErrorNotice error={currentReview?.error ?? null} />
            {needsTripReload && <ErrorNotice error={{ message: 'This trip changed. Reload the trip before continuing review.' }} />}
            <ErrorNotice error={error} />
            {notice && <p className="success-text" role="status">{notice}</p>}
            <button
              type="button"
              className="button-quiet"
              disabled={busy || !loaded}
              onClick={() => setReadCount((value) => value + 1)}
            >Refresh review</button>
            {requirements && detail?.input?.source === 'pasted_text' && (
              <QuoteContext url={entry.original_url} requirements={requirements} text={detail.input.text} />
            )}
            {review?.review_state === 'complete' && !hasSavedFacts && (
              <p className="notice notice-warning" role="status">
                Your review contains no confirmed facts. Comparison will show unknown values until you confirm suggestions or enter details manually.
              </p>
            )}
            {detail?.input && (
              <details className="review-source">
                <summary>{source === 'apify_import' ? 'Saved import excerpts' : 'Saved listing text'} · input {inputRevision}</summary>
                <pre>{detail.input.text}</pre>
              </details>
            )}
            {source === 'pasted_text' && (
              <div className="extraction-panel">
                <p className="hint" id={fieldId + '-disclosure'}>Extraction sends the saved listing text to Google Gemini. Google may use content sent through its free service to improve its products. You can review and enter facts manually.</p>
                <div className="form-actions">
                  <button
                    type="button"
                    className={candidate || hasSavedFacts ? 'button-secondary' : 'button-primary'}
                    aria-describedby={fieldId + '-disclosure'}
                    disabled={disabled || !loaded || needsTripReload || extractionState === 'running'}
                    onClick={extract}
                  >{extracting ? 'Extracting…' : extractionState === 'not_requested' ? 'Extract saved text' : 'Retry extraction'}</button>
                </div>
                <p className="hint" role="status">{extracting ? 'Extracting saved listing text…' : extractionLabels[extractionState]}</p>
                {failure && <p className="notice notice-warning" role="status">{failure.message} The saved text is available for manual review.</p>}
                {draftId && (
                  <p className="hint attempt-id">
                    {failure ? 'Previous successful draft' : 'Latest successful draft'} <code>{draftId}</code>
                    {' · '}{extraction?.draft?.model_version}{' · '}{extraction?.draft?.prompt_version}
                  </p>
                )}
              </div>
            )}
            {review && (
              <form onSubmit={save} noValidate>
                <p className="hint">
                  {review.review_state === 'stale' ? 'The prior review belongs to older input. Review the current input to use it in comparison.'
                    : hasSavedFacts ? 'Your saved facts are used for comparison.'
                      : 'Open a section below and choose Edit to enter facts manually. Leave missing details unknown.'}
                </p>
                {candidate && <p className="hint">Check each proposed fact against the source and tick Confirm for the ones you trust. Select Save review to use them in comparison.</p>}
                {needsRebase && (
                  <div className="notice notice-warning">
                    <p>{changedSource
                      ? 'The source or draft changed. Check your edits against the latest facts and choose which proposals to confirm again.'
                      : 'The saved review changed. Check your edits against the latest facts before saving.'}</p>
                    <button type="button" className="button-secondary" disabled={busy || needsTripReload} onClick={() =>
                      setChanges({ ...basis, edits, confirmed: changedSource ? [] : confirmed })
                    }>Use latest review with my edits</button>
                  </div>
                )}
                <fieldset disabled={busy}>
                  {factSections.map((section) => {
                    const items = fields.filter((field) => field.section === section)
                    const proposals = items.filter((field) => observed(observationAt(candidate, field.path))).length
                    return (
                      <details className="review-group" key={section} open={expanded.includes(section)}
                        onToggle={(event) => {
                          const isOpen = event.currentTarget.open
                          setExpanded((previous) => {
                            if (previous.includes(section) === isOpen) return previous
                            return isOpen ? [...previous, section] : previous.filter((item) => item !== section)
                          })
                        }}>
                        <summary>{section}{proposals > 0 && <span className="hint">{proposals} proposed</span>}</summary>
                        {section === 'Quote' && <p className="hint">Enter dates, guests, pets and fees from the captured quote. Use the whole-stay total when available.</p>}
                        {items.map(renderField)}
                        {section === 'Listing and sleeping' && (
                          <button type="button" className="button-quiet" disabled={Boolean(needsRebase || needsTripReload)}
                            onClick={addArrangement}>Add sleeping arrangement</button>
                        )}
                      </details>
                    )
                  })}
                </fieldset>
                {!hasChanges && review.review_state !== 'complete' && (
                  <label className="check-option">
                    <input type="checkbox" checked={allowEmpty} disabled={busy}
                      onChange={(event) => setUnknownBasis(event.currentTarget.checked ? unknownKey : '')} />
                    I reviewed the source and want to leave all facts unknown.
                  </label>
                )}
                <div className="form-actions">
                  <button
                    type="submit"
                    className="button-primary"
                    disabled={disabled || !loaded || needsTripReload || Boolean(needsRebase) || (!hasChanges && !allowEmpty)}
                  >Save review</button>
                  {hasChanges && <span className="hint">{confirmed.length} to confirm · {Object.keys(edits).length} to edit</span>}
                </div>
              </form>
            )}
          </>
        )}
      </div>
    </section>
  )
}
