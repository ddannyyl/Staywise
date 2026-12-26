import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api } from './api'
import type { DestinationCandidate, Requirements, RouteEstimateOutcome, Trip } from './api'
import { FactSource } from './FactEditor'
import { fieldForPath, observationLabel, observationText } from './factFields'
import { ErrorNotice } from './feedback'
import type { FormError } from './feedback'
import { formProblem } from './formProblem'
import type { ComparisonResult, ComponentName, ListingComparison, ReviewView } from './reviewTypes'

const eligibilityLabels = {
  eligible: 'Eligible',
  ineligible: 'Ineligible',
  needs_verification: 'Needs verification',
}

const componentLabels: Record<ComponentName, string> = {
  price: 'Price vs. target',
  amenities: 'Valued amenities',
  driving: 'Driving',
}

const componentOrder: ComponentName[] = ['price', 'amenities', 'driving']

function displayScore(value: string): string {
  const [whole, fraction] = value.split('.')
  if (!/^\d+$/.test(whole) || (fraction && !/^\d+$/.test(fraction))) return Number(value).toFixed(2)
  const cents = (fraction ?? '').padEnd(3, '0')
  const hundredths = Number(whole) * 100 + Number(cents.slice(0, 2)) + Number(cents[2] >= '5')
  return (hundredths / 100).toFixed(2)
}

function finiteNumber(value: string | number | null | undefined): number | null {
  if (value === null || value === undefined || value === '') return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}

function minutesFromTarget(actual: number, target: number): string {
  const difference = actual - target
  if (difference > 0) return `${difference} min over target`
  if (difference < 0) return `${Math.abs(difference)} min under target`
  return 'At target'
}

function TravelSettings({ trip, disabled, busy, onSave }: {
  trip: Trip
  disabled: boolean
  busy: boolean
  onSave: (changes: Partial<Requirements>) => Promise<Trip>
}) {
  const savedDestination = trip.requirements.target_destination
  const [destinationText, setDestinationText] = useState(savedDestination?.label ?? '')
  const [targetText, setTargetText] = useState(String(trip.requirements.target_driving_minutes ?? ''))
  const [candidates, setCandidates] = useState<DestinationCandidate[]>([])
  const [selectedCandidate, setSelectedCandidate] = useState<DestinationCandidate | null>(null)
  const [searching, setSearching] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<FormError | null>(null)
  const [notice, setNotice] = useState('')

  async function searchDestination() {
    const label = destinationText.trim()
    if (!label) {
      setError({ message: 'Enter a destination before searching.' })
      return
    }
    setError(null)
    setNotice('')
    setSearching(true)
    try {
      const result = await api.destinationCandidates(trip.trip_id, label)
      setCandidates(result.candidates)
      setSelectedCandidate(null)
      if (!result.candidates.length) setNotice('No destination suggestions found. Try a more specific place name.')
      else if (result.issues.length) setNotice(`${result.candidates.length} suggestions found; some provider results could not be used.`)
    } catch (problem) {
      setError(formProblem(problem) ?? { message: 'Destination search failed. Your entry is still here; try again.' })
    } finally {
      setSearching(false)
    }
  }

  async function saveTravel(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (disabled || saving) return
    const trimmedTarget = targetText.trim()
    const targetNumber = trimmedTarget ? Number(trimmedTarget) : null
    if (trimmedTarget && (!Number.isFinite(targetNumber) || targetNumber! <= 0)) {
      setError({ message: 'Enter a driving target greater than zero minutes, or clear it.' })
      return
    }
    const destinationChanged = destinationText.trim() !== (savedDestination?.label ?? '')
    if (destinationChanged && destinationText.trim() && !selectedCandidate) {
      setError({ message: 'Search and select a destination suggestion before saving this destination.' })
      return
    }
    const changes: Partial<Requirements> = {}
    if (trimmedTarget !== String(trip.requirements.target_driving_minutes ?? '')) {
      changes.target_driving_minutes = targetNumber === null ? null : trimmedTarget
    }
    if (selectedCandidate) {
      changes.target_destination = {
        label: selectedCandidate.label,
        coordinates: selectedCandidate.coordinates,
        confirmed_by_user: true,
      }
    } else if (destinationChanged && !destinationText.trim()) {
      changes.target_destination = null
    }
    if (!Object.keys(changes).length) {
      setNotice('Driving settings are already saved.')
      return
    }

    setError(null)
    setNotice('')
    setSaving(true)
    try {
      const updated = await onSave(changes)
      setDestinationText(updated.requirements.target_destination?.label ?? '')
      setTargetText(String(updated.requirements.target_driving_minutes ?? ''))
      setCandidates([])
      setSelectedCandidate(null)
      setNotice('Driving settings saved.')
    } catch (problem) {
      setError(formProblem(problem) ?? { message: 'Driving settings were not saved. Your entries are still here; reload or try again.' })
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="travel-settings" aria-labelledby="travel-settings-title">
      <div className="panel-heading">
        <h3 id="travel-settings-title">Driving preferences</h3>
        <p>Set a destination and a target time. Going over your target lowers the driving score; it does not reject a stay.</p>
      </div>
      <form onSubmit={saveTravel} noValidate>
        <ErrorNotice error={error} />
        <fieldset disabled={disabled || busy || saving}>
          <div className="travel-controls">
            <div className="field">
              <label htmlFor={`travel-destination-${trip.trip_id}`}>Destination</label>
              <input
                id={`travel-destination-${trip.trip_id}`}
                disabled={searching}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
                    event.preventDefault()
                    void searchDestination()
                  }
                }}
                value={destinationText}
                maxLength={500}
                autoComplete="off"
                onChange={(event) => {
                  setDestinationText(event.currentTarget.value)
                  setSelectedCandidate(null)
                  setCandidates([])
                  setNotice('')
                }}
                aria-describedby={`travel-destination-hint-${trip.trip_id}`}
                placeholder="City, town, or destination"
              />
              <p className="hint" id={`travel-destination-hint-${trip.trip_id}`}>
                {savedDestination?.confirmed_by_user
                  ? `Saved destination · ${savedDestination.coordinates?.precision ?? 'coordinates not set'}`
                  : 'Search and choose a suggestion to save a destination.'}
              </p>
            </div>
            <div className="field">
              <label htmlFor={`target-driving-${trip.trip_id}`}>Driving target (minutes)</label>
              <input
                id={`target-driving-${trip.trip_id}`}
                type="number"
                min="0.01"
                step="any"
                inputMode="decimal"
                value={targetText}
                onChange={(event) => { setTargetText(event.currentTarget.value); setNotice('') }}
                aria-describedby={`target-driving-hint-${trip.trip_id}`}
                placeholder="e.g. 60"
              />
              <p className="hint" id={`target-driving-hint-${trip.trip_id}`}>A positive target is required to score driving and show an overall score. Without one, both remain unavailable.</p>
            </div>
          </div>
        </fieldset>
        <div className="form-actions">
          <button type="button" className="button-secondary" onClick={searchDestination} disabled={disabled || busy || searching || !destinationText.trim()}>
            {searching ? 'Searching…' : 'Find destination'}
          </button>
          <button type="submit" className="button-primary" disabled={disabled || busy || saving || searching}>
            {saving ? 'Saving…' : 'Save driving settings'}
          </button>
          {notice && <span className="success-text" role="status">{notice}</span>}
        </div>
        {searching && <p className="hint" role="status">Searching destination suggestions…</p>}
        {candidates.length > 0 && (
          <fieldset className="destination-candidates" disabled={disabled || busy || saving}>
            <legend>Choose the destination that matches your trip</legend>
            {candidates.map((candidate, index) => (
              <label className="destination-option" key={`${candidate.label}/${index}`}>
                <input
                  type="radio"
                  name={`destination-candidate-${trip.trip_id}`}
                  checked={selectedCandidate === candidate}
                  onChange={() => {
                    setSelectedCandidate(candidate)
                    setDestinationText(candidate.label)
                    setNotice('Choose “Save driving settings” to confirm this destination.')
                    setError(null)
                  }}
                />
                <span><strong>{candidate.label}</strong><small>Coordinate precision: {candidate.coordinates.precision}</small></span>
              </label>
            ))}
          </fieldset>
        )}
        {savedDestination && <p className="hint saved-destination">Current destination is saved. Searching or choosing another suggestion does not replace it until you save.</p>}
      </form>
    </section>
  )
}

function ReviewedDetails({ tripId, revision, listing }: { tripId: string; revision: number; listing: ListingComparison }) {
  const { listing_id: listingId, snapshot_revision: snapshotRevision } = listing
  const [readCount, setReadCount] = useState(0)
  const [loaded, setLoaded] = useState<{ key: string; review?: ReviewView; error?: FormError }>()
  const key = [revision, snapshotRevision, readCount].join('/')
  const current = loaded?.key === key ? loaded : undefined
  const snapshot = current?.review?.snapshot

  useEffect(() => {
    if (snapshotRevision === null) return
    let active = true
    api.getFacts(tripId, listingId).then(
      (review) => {
        if (!active) return
        if (review.review_state !== 'complete' || review.snapshot?.snapshot_revision !== snapshotRevision) {
          setLoaded({ key, error: { message: 'This listing review changed. Refresh the comparison for its latest facts.' } })
        } else {
          setLoaded({ key, review })
        }
      },
      (problem: unknown) => {
        if (active) setLoaded({ key, error: formProblem(problem) ?? { message: 'Unable to load saved facts.' } })
      },
    )
    return () => { active = false }
  }, [key, listingId, snapshotRevision, tripId])

  if (snapshotRevision === null) return <p className="hint">No reviewed facts for the current input.</p>
  if (!current) return <p className="hint" role="status">Loading reviewed facts…</p>
  if (current.error) {
    return (
      <>
        <ErrorNotice error={current.error} />
        <button type="button" className="button-secondary" onClick={() => setReadCount((count) => count + 1)}>Retry facts</button>
      </>
    )
  }
  if (!snapshot) return null
  return (
    <dl className="comparison-facts">
      {[snapshot.max_humans, snapshot.bedrooms, snapshot.beds].every(fact => !fact || fact.state === 'unknown') && (
        <div>
          <dt>Sleeping details missing</dt>
          <dd><a href={'#listing-' + listingId}>Open the listing</a> and choose View reviewed facts. Extract saved text or enter details, then confirm and save them.</dd>
        </div>
      )}
      <div><dt>Maximum humans</dt><dd>{observationText(snapshot.max_humans)}</dd></div>
      <div><dt>Bedrooms</dt><dd>{observationText(snapshot.bedrooms)}</dd></div>
      <div><dt>Beds</dt><dd>{observationText(snapshot.beds)}</dd></div>
      <div>
        <dt>Cancellation terms</dt>
        <dd>{observationText(snapshot.cancellation)}</dd>
      </div>
    </dl>
  )
}

function ResultCard({ listing, trip, position }: { listing: ListingComparison; trip: Trip; position: number }) {
  const quoteCurrency = listing.quoted_total?.currency ?? 'Currency unknown'
  const driving = listing.components.driving
  const route = listing.route
  const actualMinutes = route?.state === 'available' ? finiteNumber(route.minutes) : null
  const targetMinutes = finiteNumber(trip.requirements.target_driving_minutes)
  return (
    <article className="listing-card result-card" aria-labelledby={'result-' + listing.listing_id}>
      <div className="listing-heading">
        <h3 id={'result-' + listing.listing_id}>Listing {position}</h3>
        <span className={'tag result-' + listing.eligibility}>{eligibilityLabels[listing.eligibility]}</span>
      </div>
      <p className="listing-url">{listing.original_url}</p>
      <dl className="comparison-facts comparison-quote">
        <div>
          <dt>Comparable trip total</dt>
          <dd className="trip-total">
            {listing.price_comparable && listing.comparable_total !== null
              ? trip.requirements.currency + ' ' + listing.comparable_total : 'Unavailable'}
          </dd>
        </div>
        {!listing.price_comparable && listing.quoted_total && (
          <div>
            <dt>Captured total · {listing.quoted_total.fact_status === 'unverified' ? 'unverified' : 'quote context differs or is incomplete'}</dt>
            <dd>{quoteCurrency} {listing.quoted_total.amount}</dd>
          </div>
        )}
      </dl>
      <dl className="component-list">
        {componentOrder.map((name) => {
          const component = listing.components[name]
          if (!component) return null
          const { value, matched, unresolved, basis } = component
          return (
            <div key={name}>
              <dt>{componentLabels[name]}</dt>
              <dd>
                <span>{component.status === 'known' && value !== null ? displayScore(value) + ' / 100' : 'Unknown'}</span>
                {name === 'amenities' && matched !== null && (
                  <span className="hint">{matched} of {basis.selected} matched · {unresolved ?? 0} unresolved</span>
                )}
                {name === 'price' && basis.target !== null && (
                  <span className="hint">Target {basis.currency} {basis.target}</span>
                )}
              </dd>
            </div>
          )
        })}
      </dl>
      <section className="overall-score" aria-label={`Overall score for listing ${position}`}>
        <h4>Overall value</h4>
        {listing.overall !== null
          ? <p><strong>{displayScore(listing.overall)} / 100</strong>{listing.recommendation && <span className="tag score-leader">{listing.recommendation === 'leader' ? 'Leader' : 'Co-leader'}</span>}</p>
          : <p className="hint">Unavailable until every applicable score component is known.</p>}
      </section>
      <section className="route-detail" aria-label={`Driving estimate for listing ${position}`}>
        <h4>Driving estimate</h4>
        {route?.state === 'available' && actualMinutes !== null ? (
          <>
            <p><strong>Estimated {actualMinutes} min</strong>{route.km !== null && ` · ${route.km} km`}</p>
            <p className="hint">Coordinate precision: {route.origin?.precision ?? 'unknown'} origin, {route.destination?.precision ?? 'unknown'} destination. Traffic is not included.</p>
            {targetMinutes !== null && <p className="hint">{minutesFromTarget(actualMinutes, targetMinutes)}{driving?.status === 'unknown' ? ' · this estimate does not contribute to the driving score' : ''}.</p>}
            {route.retrieved_at && <p className="hint">Retrieved {new Date(route.retrieved_at).toLocaleString()} · {route.provider ?? 'provider unknown'}</p>}
          </>
        ) : route?.state === 'stale' ? (
          <p className="hint">The saved estimate uses older trip or listing coordinates. Refresh driving estimates.</p>
        ) : route?.state === 'unavailable' ? (
          <p className="hint">The last estimate is unavailable. Request a new estimate.</p>
        ) : (
          <p className="hint">No current driving estimate. Request estimates after saving a destination and target.</p>
        )}
      </section>
      <ReviewedDetails tripId={trip.trip_id} revision={trip.revision} listing={listing} />
      <details className="result-details">
        <summary>Reasons and verification questions</summary>
        <ul className="reason-list">
          {listing.reasons.map((reason, index) => (
            <li key={reason.code + '/' + reason.fact_path + '/' + index}>
              <strong>{fieldForPath(reason.fact_path)?.label ?? observationLabel(reason.fact_path)} · {observationLabel(reason.severity)}</strong>
              <p>{reason.message}</p>
              {reason.conditions && <p className="hint">Conditions · {reason.conditions}</p>}
              {reason.provenance && <FactSource provenance={reason.provenance} />}
            </li>
          ))}
        </ul>
        {listing.verification_questions.length > 0 && (
          <>
            <h4>Verify with the listing or host</h4>
            <ul className="verification-questions">
              {listing.verification_questions.map((question) => <li key={question}>{question}</li>)}
            </ul>
          </>
        )}
      </details>
    </article>
  )
}

function displayReviewedCount(review: ReviewView | undefined, path: 'beds' | 'bedrooms'): string {
  const fact = review?.snapshot?.[path]
  if (!fact || fact.state !== 'known' || fact.value === null) return 'Unknown'
  const supported = fact.source === 'user_edit' || fact.confirmed_by_user || (
    fact.support_validated && fact.input_id !== null && fact.evidence_text !== null
    && (fact.source !== 'apify_import' || fact.json_pointer !== null)
  )
  if (!supported) return 'Needs confirmation'
  return `${fact.value}`
}

function amenityMatchText(listing: ListingComparison): string {
  const component = listing.components.amenities
  if (!component) return 'No valued amenities selected'
  if (component.matched === null) return 'Unknown'
  const selected = component.basis.selected ?? '?'
  const unresolved = component.unresolved ?? 0
  return `${component.matched} confirmed matches of ${selected}${unresolved ? ` · ${unresolved} unresolved` : ''}`
}

function PairwiseSummary({ trip, result, reloads }: {
  trip: Trip
  result: ComparisonResult
  reloads: number
}) {
  const [leftId, setLeftId] = useState(result.listings[0]?.listing_id ?? '')
  const [rightId, setRightId] = useState(result.listings[1]?.listing_id ?? '')
  const [retry, setRetry] = useState(0)
  const [loaded, setLoaded] = useState<{ key: string; reviews: Record<string, ReviewView | undefined>; error?: string }>()
  const pairKey = [trip.trip_id, result.basis_revision, reloads, retry, leftId, rightId].join('/')
  const left = result.listings.find((listing) => listing.listing_id === leftId)
  const right = result.listings.find((listing) => listing.listing_id === rightId)
  const current = loaded?.key === pairKey ? loaded : undefined

  useEffect(() => {
    if (left && right && left.listing_id === right.listing_id) return
    const selected = [left, right].filter((listing): listing is ListingComparison => Boolean(listing))
    if (!selected.length) return
    let active = true
    Promise.all(selected.map(async (listing) => {
      if (listing.snapshot_revision === null) return [listing.listing_id, undefined] as const
      const review = await api.getFacts(trip.trip_id, listing.listing_id)
      if (review.review_state !== 'complete' || review.snapshot?.snapshot_revision !== listing.snapshot_revision) {
        throw new Error(`Listing ${result.listings.findIndex((item) => item.listing_id === listing.listing_id) + 1} facts changed; reload the comparison.`)
      }
      return [listing.listing_id, review] as const
    })).then((entries) => {
      if (active) setLoaded({ key: pairKey, reviews: Object.fromEntries(entries) })
    }).catch(() => {
      if (active) setLoaded({ key: pairKey, reviews: {}, error: 'Unable to load current beds and bedrooms. Retry or reload the trip.' })
    })
    return () => { active = false }
  }, [left, pairKey, result.listings, right, trip.trip_id])

  if (result.listings.length < 2) return null
  const leftIndex = result.listings.findIndex((listing) => listing.listing_id === leftId)
  const rightIndex = result.listings.findIndex((listing) => listing.listing_id === rightId)
  const leftReview = current?.reviews[leftId]
  const rightReview = current?.reviews[rightId]
  const leftTotal = left?.price_comparable ? finiteNumber(left.comparable_total) : null
  const rightTotal = right?.price_comparable ? finiteNumber(right.comparable_total) : null
  const leftMinutes = left?.route?.state === 'available' ? finiteNumber(left.route.minutes) : null
  const rightMinutes = right?.route?.state === 'available' ? finiteNumber(right.route.minutes) : null
  const precisionText = (listing: ListingComparison) => `${listing.route?.origin?.precision ?? 'unknown'} origin / ${listing.route?.destination?.precision ?? 'unknown'} destination`
  const leftTarget = finiteNumber(trip.requirements.target_driving_minutes)

  return (
    <section className="pairwise-panel" aria-labelledby="pairwise-title">
      <div className="panel-heading">
        <h3 id="pairwise-title">Compare two listings</h3>
        <p>Review the differences side by side. This does not create a separate ranking.</p>
      </div>
      <div className="field-grid pair-selectors">
        <div className="field">
          <label htmlFor="pairwise-left">First listing</label>
          <select id="pairwise-left" value={leftId} onChange={(event) => setLeftId(event.currentTarget.value)}>
            {result.listings.map((listing, index) => <option key={listing.listing_id} value={listing.listing_id}>Listing {index + 1}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="pairwise-right">Second listing</label>
          <select id="pairwise-right" value={rightId} onChange={(event) => setRightId(event.currentTarget.value)}>
            {result.listings.map((listing, index) => <option key={listing.listing_id} value={listing.listing_id}>Listing {index + 1}</option>)}
          </select>
        </div>
      </div>
      {leftId === rightId && <p className="hint" role="status">Choose two different listings to compare.</p>}
      {current?.error && <><ErrorNotice error={{ message: current.error }} /><button type="button" className="button-secondary" onClick={() => setRetry((value) => value + 1)}>Retry pairwise facts</button></>}
      {!current && leftId !== rightId && <p className="hint" role="status">Loading current sleeping facts…</p>}
      {left && right && leftId !== rightId && current && !current.error && (
        <div className="pairwise-grid" aria-label={`Differences between listing ${leftIndex + 1} and listing ${rightIndex + 1}`}>
          <div><h4>Comparable price</h4><p>Listing {leftIndex + 1}: {leftTotal === null ? 'Not comparable' : `${trip.requirements.currency} ${left.comparable_total}`}</p><p>Listing {rightIndex + 1}: {rightTotal === null ? 'Not comparable' : `${trip.requirements.currency} ${right.comparable_total}`}</p>
            {leftTotal !== null && rightTotal !== null && <p className="hint">{leftTotal === rightTotal ? 'The comparable totals are the same.' : `Difference: ${trip.requirements.currency} ${Math.abs(leftTotal - rightTotal).toFixed(2)}.`}</p>}
          </div>
          <div><h4>Estimated driving</h4><p>Listing {leftIndex + 1}: {leftMinutes === null ? 'Unknown' : `${leftMinutes} min (${precisionText(left)})`}</p><p>Listing {rightIndex + 1}: {rightMinutes === null ? 'Unknown' : `${rightMinutes} min (${precisionText(right)})`}</p>
            {leftMinutes !== null && rightMinutes !== null && <p className="hint">{leftMinutes === rightMinutes ? 'The estimates are the same.' : `Difference: ${Math.abs(leftMinutes - rightMinutes)} min.`}{leftTarget !== null ? ` Target: ${leftTarget} min; ${minutesFromTarget(leftMinutes, leftTarget)} vs. ${minutesFromTarget(rightMinutes, leftTarget)}.` : ''}</p>}
          </div>
          <div><h4>Sleeping</h4><p>Listing {leftIndex + 1}: {displayReviewedCount(leftReview, 'beds')} beds · {displayReviewedCount(leftReview, 'bedrooms')} bedrooms</p><p>Listing {rightIndex + 1}: {displayReviewedCount(rightReview, 'beds')} beds · {displayReviewedCount(rightReview, 'bedrooms')} bedrooms</p></div>
          <div><h4>Selected amenities</h4><p>Listing {leftIndex + 1}: {amenityMatchText(left)}</p><p>Listing {rightIndex + 1}: {amenityMatchText(right)}</p></div>
        </div>
      )}
    </section>
  )
}

function routeReason(reason: string | null): string {
  if (!reason) return 'Estimate unavailable.'
  const messages: Record<string, string> = {
    review_required: 'Review this listing before requesting a route.',
    coordinates_missing: 'This listing has no current reviewed coordinates.',
    unroutable: 'No driving route was returned for this listing.',
    provider_disabled: 'Driving estimates are disabled in this backend setup.',
    provider_not_configured: 'Add the backend routing key and enable routing to request estimates.',
    provider_quota_exceeded: 'The routing provider limit was reached. Try later; saved estimates remain available.',
    provider_access_denied: 'The routing provider rejected its key or access.',
    provider_response_invalid: 'The routing provider returned unusable data for this listing.',
  }
  return messages[reason] ?? 'The route could not be estimated. Other listing information is preserved.'
}

export default function ComparisonPanel({ trip, reloads, needsReload, busy, onUpdateTravel, onEstimateRoutes }: {
  trip: Trip
  reloads: number
  needsReload: boolean
  busy: boolean
  onUpdateTravel: (changes: Partial<Requirements>) => Promise<Trip>
  onEstimateRoutes: () => Promise<{ outcomes: RouteEstimateOutcome[] }>
}) {
  const [requests, setRequests] = useState(0)
  const [loaded, setLoaded] = useState<{ key: string; result?: ComparisonResult; error?: FormError }>()
  const [routeOutcomes, setRouteOutcomes] = useState<{ basis: string; outcomes: RouteEstimateOutcome[] } | null>(null)
  const [routeError, setRouteError] = useState<{ basis: string; error: FormError } | null>(null)
  const [routing, setRouting] = useState(false)
  const { trip_id: tripId, revision } = trip
  const key = [tripId, revision, reloads, requests].join('/')
  const routeBasis = [tripId, revision, reloads].join('/')
  const currentRouteOutcomes = routeOutcomes?.basis === routeBasis ? routeOutcomes.outcomes : null
  const currentRouteError = routeError?.basis === routeBasis ? routeError.error : null
  const current = !needsReload && loaded?.key === key ? loaded : undefined
  const loading = !needsReload && requests > 0 && !current

  async function requestRoutes() {
    if (routing || busy || needsReload) return
    setRouting(true)
    setRouteError(null)
    try {
      const result = await onEstimateRoutes()
      setRouteOutcomes({ basis: routeBasis, outcomes: result.outcomes })
      setRequests((count) => count + 1)
    } catch (problem) {
      setRouteError({ basis: routeBasis, error: formProblem(problem) ?? { message: 'Driving estimates could not be refreshed. Previously saved estimates are preserved.' } })
    } finally {
      setRouting(false)
    }
  }

  useEffect(() => {
    if (!requests || needsReload) return
    let active = true
    api.compare(tripId).then(
      (result) => {
        if (!active) return
        if (result.basis_revision === revision) setLoaded({ key, result })
        else setLoaded({ key, error: { message: 'The saved trip changed. Reload the trip to refresh the comparison.' } })
      },
      (problem: unknown) => {
        if (active) setLoaded({ key, error: formProblem(problem) ?? { message: 'Reload the trip to refresh the comparison.' } })
      },
    )
    return () => { active = false }
  }, [key, needsReload, requests, revision, tripId])

  return (
    <section className="comparison-section" aria-labelledby="comparison-title">
      <TravelSettings
        key={`${tripId}/${reloads}`}
        trip={trip}
        disabled={needsReload}
        busy={busy}
        onSave={onUpdateTravel}
      />
      <div className="panel-heading">
        <h2 id="comparison-title">Listing comparison</h2>
        <p>You can compare saved facts without driving estimates. The overall score needs driving data.</p>
        {trip.entries.map((entry, index) => entry.review_state !== 'complete' && (
          <p key={entry.listing_id}>
            <a href={`#listing-${entry.listing_id}`}>Listing {index + 1}</a>
            {entry.input_source
              ? ' needs review. Open Review facts, confirm or correct the details, then select Save review.'
              : ' needs details. Import the listing or paste its text, then review the facts.'}
          </p>
        ))}
        <div className="form-actions">
          <button type="button" className="button-secondary" disabled={busy || needsReload || routing
            || !trip.requirements.target_destination?.confirmed_by_user
            || !trip.requirements.target_destination.coordinates
            || trip.requirements.target_driving_minutes === null}
            onClick={() => void requestRoutes()}>
            {routing ? 'Getting estimates…' : currentRouteOutcomes ? 'Refresh driving estimates' : 'Get driving estimates'}
          </button>
          <button type="button" className="button-primary" disabled={loading || needsReload || busy}
            onClick={() => setRequests((count) => count + 1)}>
            {loading ? 'Comparing…' : requests ? 'Refresh comparison' : 'Compare listings'}
          </button>
          {loading && <span className="hint" role="status">Checking current saved facts…</span>}
          {current?.result && <span className="hint" role="status">Compared trip revision {current.result.basis_revision}.</span>}
        </div>
      </div>
      <ErrorNotice error={current?.error ?? null} />
      {currentRouteError && <ErrorNotice error={currentRouteError} />}
      {routing && <p className="hint" role="status">Requesting one batch of driving estimates. Listing reviews are unchanged.</p>}
      {currentRouteOutcomes && (
        <ul className="route-outcomes" aria-label="Driving estimate results">
          {currentRouteOutcomes.map((outcome) => {
            const index = trip.entries.findIndex((entry) => entry.listing_id === outcome.listing_id)
            const minutes = finiteNumber(outcome.minutes)
            return (
              <li key={outcome.listing_id}>
                <strong>Listing {index + 1}</strong>{' '}
                {outcome.state === 'available' && minutes !== null
                  ? `Estimated ${minutes} min · ${outcome.km} km (${outcome.precision ?? 'unknown'} coordinates)`
                  : routeReason(outcome.reason)}
                {outcome.retrieved_at && <span className="hint"> · Retrieved {new Date(outcome.retrieved_at).toLocaleString()}</span>}
              </li>
            )
          })}
        </ul>
      )}
      {current?.result && (
        <>
          <PairwiseSummary key={`${current.result.basis_revision}/${current.result.listings.map((item) => item.listing_id).join('/')}`} trip={trip} result={current.result} reloads={reloads} />
          <div className="listing-grid">
            {current.result.listings.map((listing, index) => (
              <ResultCard listing={listing} trip={trip} position={index + 1} key={listing.listing_id} />
            ))}
          </div>
        </>
      )}
    </section>
  )
}
