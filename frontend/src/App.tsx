import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api, RequestError } from './api'
import type { Entry, ListingDetail, Trip } from './api'
import { ErrorNotice } from './feedback'
import type { FormError } from './feedback'
import { formProblem } from './formProblem'
import ListingCard from './ListingCard'
import ListingReview from './ListingReview'
import PreferencesPanel from './PreferencesPanel'
import ComparisonPanel from './ComparisonPanel'
import type { PreferencesView, ReviewChoices } from './reviewTypes'
import { RequirementsForm, ShortlistForm } from './TripForms'
import './App.css'

const initialTripId = new URL(window.location.href).searchParams.get('trip') ?? ''
const uuidPattern = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i

const recentKey = 'staywise.lastTripId'

function lastTripId() {
  try {
    const id = localStorage.getItem(recentKey) ?? ''
    return uuidPattern.test(id) ? id : ''
  } catch {
    return ''
  }
}

function rememberTrip(trip: Trip) {
  const url = new URL(window.location.href)
  url.searchParams.set('trip', trip.trip_id)
  window.history.replaceState(null, '', url)
  try {
    localStorage.setItem(recentKey, trip.trip_id)
  } catch {
    // The workspace link still works when browser storage is unavailable.
  }
}

function App() {
  const [trip, setTrip] = useState<Trip | null>(null)
  const [pending, setPending] = useState(initialTripId ? 'open' : '')
  const running = useRef(false)
  const [reloads, setReloads] = useState(0)
  const [reloadMessage, setReloadMessage] = useState('')
  const [openId, setOpenId] = useState(() => initialTripId || lastTripId())
  const [loadError, setLoadError] = useState<FormError | null>(null)
  const [savedNotice, setSavedNotice] = useState('')
  const loadPanel = useRef<HTMLDetailsElement>(null)

  useEffect(() => {
    if (!initialTripId) return
    let active = true
    const load = async () => {
      try {
        if (!uuidPattern.test(initialTripId)) throw new Error('Enter the saved trip ID.')
        const result = await api.getTrip(initialTripId)
        if (active) {
          setTrip(result)
          rememberTrip(result)
          setSavedNotice('Saved trip opened.')
        }
      } catch (problem) {
        if (active) {
          setLoadError(formProblem(problem))
          if (loadPanel.current) loadPanel.current.open = true
        }
      } finally {
        if (active) setPending('')
      }
    }
    void load()
    return () => { active = false }
  }, [])

  async function run<T>(action: string, operation: () => Promise<T>, write = false): Promise<T> {
    if (running.current) throw new Error('Wait for the current trip action to finish.')
    running.current = true
    setPending(action)
    try {
      return await operation()
    } catch (problem) {
      if (problem instanceof RequestError && ['STALE_REVISION', 'STALE_INPUT_REVISION', 'STALE_DRAFT', 'STALE_UNION', 'EXTRACTION_INPUT_CHANGED', 'ROUTE_BASIS_CHANGED'].includes(problem.code)) {
        setReloadMessage('This trip changed since it was loaded. Reload the trip, review your edits, and submit them again.')
      } else if (write && problem instanceof RequestError && ['NETWORK', 'UNEXPECTED_RESPONSE'].includes(problem.code)) {
        setReloadMessage('The last change could not be confirmed. Reload the trip before trying again.')
      }
      throw problem
    } finally {
      running.current = false
      setPending('')
    }
  }

  function showTrip(result: Trip) {
    setTrip(result)
    setReloads((value) => value + 1)
    rememberTrip(result)
    setOpenId(result.trip_id)
    setReloadMessage('')
  }

  async function openTrip(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const input = openId.trim()
    const id = URL.canParse(input) ? new URL(input).searchParams.get('trip') ?? '' : input
    setLoadError(null)
    if (pending) return
    if (!uuidPattern.test(id)) {
      setLoadError({ message: 'Enter a trip ID or paste the full Staywise workspace link.' })
      return
    }
    try {
      await run('open', async () => {
        const result = await api.getTrip(id)
        showTrip(result)
        setSavedNotice(trip?.trip_id === result.trip_id ? 'Trip reloaded.' : 'Saved trip opened.')
        if (loadPanel.current) loadPanel.current.open = false
      })
    } catch (problem) {
      setLoadError(formProblem(problem))
    }
  }

  async function reloadTrip() {
    if (!trip) return
    setLoadError(null)
    try {
      await run('reload', async () => {
        showTrip(await api.getTrip(trip.trip_id))
        setSavedNotice(reloadMessage ? 'Trip reloaded. Review any edits before saving again.' : 'Trip reloaded.')
      })
    } catch (problem) {
      setLoadError(formProblem(problem))
    }
  }

  async function changeListing(entry: Entry, action: 'import' | 'text', text = '') {
    if (!trip) throw new Error('Open the trip before updating a listing.')
    return run(`${entry.listing_id}/${action}`, async () => {
      const { trip_id: tripId, revision } = trip
      const entryId = entry.listing_id
      let detail: ListingDetail
      try {
        detail = action === 'text'
          ? await api.saveText(tripId, entryId, revision, text)
          : await api.importListing(tripId, entryId, revision)
      } catch (problem) {
        if (problem instanceof RequestError && ['NETWORK', 'UNEXPECTED_RESPONSE'].includes(problem.code)) {
          setReloadMessage('The last listing change could not be confirmed. Reload the trip before trying again.')
        }
        throw problem
      }

      // A listing response is only one entry. Reload all entries and requirements
      // before using any newer trip revision for another write.
      try {
        setTrip(await api.getTrip(tripId))
      } catch {
        setTrip({
          ...trip,
          entries: trip.entries.map((item) => item.listing_id === entryId ? detail.entry : item),
        })
        setReloadMessage('The listing response was received. Reload the trip before making another change.')
      }
      return detail
    })
  }

  async function updateBasis<T extends { revision: number }>(trip: Trip, result: T): Promise<T> {
    if (result.revision !== trip.revision) {
      try {
        setTrip(await api.getTrip(trip.trip_id))
      } catch {
        setReloadMessage('The change was saved. Reload the trip to continue from the latest revision.')
      }
    }
    return result
  }

  async function extractListing(entry: Entry) {
    if (!trip || entry.input_revision === null) throw new Error('Save listing text before extracting facts.')
    const inputRevision = entry.input_revision
    return run(entry.listing_id + '/extract', async () => {
      const result = await api.extract(trip.trip_id, entry.listing_id, trip.revision, inputRevision)
      if (result.revision === trip.revision) {
        setTrip({
          ...trip,
          entries: trip.entries.map((item) => item.listing_id === entry.listing_id
            ? { ...item, extraction_state: result.extraction_state } : item),
        })
      }
      return updateBasis(trip, result)
    }, true)
  }

  async function saveReview(entry: Entry, choices: ReviewChoices) {
    if (!trip || entry.input_revision === null) throw new Error('Save listing input before reviewing facts.')
    const inputRevision = entry.input_revision
    return run(entry.listing_id + '/review', async () => updateBasis(
      trip, await api.saveFacts(trip.trip_id, entry.listing_id, trip.revision, inputRevision, choices),
    ), true)
  }

  async function saveValuedAmenities(catalog: PreferencesView, ids: string[]) {
    if (!trip) throw new Error('Open the trip before saving preferences.')
    return run('amenity-choices', async () => updateBasis(
      trip, await api.savePreferences(trip.trip_id, catalog.revision, catalog.union_revision, ids),
    ), true)
  }

  async function updateTravel(changes: Partial<Trip['requirements']>) {
    if (!trip) throw new Error('Create or open a trip before saving driving settings.')
    return run('travel-settings', async () => {
      const updated = await api.updateTrip(trip.trip_id, trip.revision, changes)
      setTrip(updated)
      return updated
    }, true)
  }

  async function estimateRoutes() {
    if (!trip) throw new Error('Create or open a trip before requesting driving estimates.')
    return run('route-estimates', () => api.estimateRoutes(trip.trip_id, trip.revision), true)
  }

  const mutationsDisabled = Boolean(pending || reloadMessage)
  return (
    <>
      <header className="site-header">
        <div className="shell header-content">
          <div className="wordmark"><span className="brand-mark" aria-hidden="true" />Staywise</div>
          <details className="trip-loader" ref={loadPanel}>
            <summary>Open saved trip</summary>
            <form className="load-form" onSubmit={openTrip} noValidate>
              <div className="field">
                <label htmlFor="trip-id">Trip ID</label>
                <input
                  id="trip-id"
                  value={openId}
                  onChange={(event) => setOpenId(event.currentTarget.value)}
                  autoComplete="off"
                  spellCheck={false}
                  aria-describedby="trip-id-hint"
                  disabled={Boolean(pending)}
                  required
                />
                <p className="hint" id="trip-id-hint">Use the prefilled ID or paste a Staywise workspace link.</p>
              </div>
              <button type="submit" className="button-primary" disabled={Boolean(pending)}>
                {pending === 'open' ? 'Opening…' : 'Open trip'}
              </button>
            </form>
          </details>
        </div>
      </header>
      <main className="shell workspace">
        <div className="workspace-heading">
          <div>
            <h1>Trip workspace</h1>
            <p>Set your trip requirements, review each listing, and compare your shortlist.</p>
          </div>
          {trip && (
            <div className="workspace-actions">
              <button type="button" className="button-secondary" onClick={reloadTrip} disabled={Boolean(pending)}>
                {pending === 'reload' ? 'Reloading…' : 'Reload trip'}
              </button>
            </div>
          )}
        </div>
        {pending === 'open' && <p className="hint workspace-feedback" role="status">Loading saved trip…</p>}
        {loadError && <div className="workspace-feedback"><ErrorNotice error={loadError} /></div>}
        {reloadMessage && <div className="workspace-feedback"><ErrorNotice error={{ message: reloadMessage }} /></div>}
        {savedNotice && !reloadMessage && <p className="success-text workspace-feedback" role="status">{savedNotice}</p>}
        <div className="setup-grid">
          <RequirementsForm
            key={`requirements-${trip?.trip_id ?? 'new'}`}
            requirements={trip?.requirements}
            busy={pending === 'requirements'}
            disabled={mutationsDisabled}
            onSave={(requirements, changes) => run('requirements', async () => {
              if (trip) {
                setTrip(await api.updateTrip(trip.trip_id, trip.revision, changes))
              } else {
                showTrip(await api.createTrip(requirements))
                setSavedNotice('Trip saved. Bookmark this page to reopen it.')
              }
            })}
          />
          <ShortlistForm
            requirements={trip?.requirements}
            key={`shortlist-${trip?.trip_id ?? 'empty'}`}
            entries={trip?.entries ?? []}
            hasTrip={Boolean(trip)}
            busy={pending === 'shortlist'}
            disabled={mutationsDisabled}
            onSave={(urls) => run('shortlist', async () => {
              if (trip) setTrip(await api.saveShortlist(trip.trip_id, trip.revision, urls))
            })}
          />
        </div>
        <section className="listings-section" aria-labelledby="listings-title">
          <div className="panel-heading">
            <h2 id="listings-title">Your listings</h2>
            <p>{trip?.entries.length
              ? 'Import each listing or paste its details, then review the facts.'
              : 'Save your shortlist to start collecting listing details.'}</p>
          </div>
          {trip && (
            <div className="listing-grid">
              {trip.entries.map((entry, index) => (
                <ListingCard
                  key={entry.listing_id}
                  tripId={trip.trip_id}
                  entry={entry}
                  position={index + 1}
                  disabled={mutationsDisabled}
                  importing={pending === `${entry.listing_id}/import`}
                  saving={pending === `${entry.listing_id}/text`}
                  onImport={() => changeListing(entry, 'import')}
                  onSaveText={(text) => changeListing(entry, 'text', text)}
                >
                  <ListingReview
                    requirements={trip.requirements}
                    tripId={trip.trip_id}
                    revision={trip.revision}
                    reloads={reloads}
                    entry={entry}
                    position={index + 1}
                    disabled={mutationsDisabled}
                    busy={pending === entry.listing_id + '/extract' || pending === entry.listing_id + '/review'}
                    extracting={pending === entry.listing_id + '/extract'}
                    onExtract={() => extractListing(entry)}
                    onSave={(choices) => saveReview(entry, choices)}
                  />
                </ListingCard>
              ))}
            </div>
          )}
        </section>
        {trip && trip.entries.length > 0 && (
          <>
            <PreferencesPanel
              key={'preferences-' + trip.trip_id}
              trip={trip}
              reloads={reloads}
              disabled={mutationsDisabled}
              busy={['preference-text', 'amenity-choices', 'preference-suggestions'].includes(pending)}
              onSaveText={(text) => run('preference-text', async () => {
                setTrip(await api.updateTrip(trip.trip_id, trip.revision, { optional_preferences_text: text }))
              }, true)}
              onSaveChoices={saveValuedAmenities}
              onSuggest={(catalog, text) => run('preference-suggestions',
                () => api.suggestPreferences(trip.trip_id, catalog.revision, catalog.union_revision, text))}
            />
            <ComparisonPanel
              key={'comparison-' + trip.trip_id}
              trip={trip}
              reloads={reloads}
              needsReload={Boolean(reloadMessage)}
              busy={Boolean(pending)}
              onUpdateTravel={updateTravel}
              onEstimateRoutes={estimateRoutes}
            />
          </>
        )}
      </main>
    </>
  )
}

export default App
