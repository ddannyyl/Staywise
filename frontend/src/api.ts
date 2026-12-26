import type {
  ComparisonResult, ExtractionState, ExtractionView, InputSource, ListingFacts,
  PreferenceSuggestionView, PreferencesView, ProviderFailure, ReviewChoices, ReviewState, ReviewView,
} from './reviewTypes'

export interface Requirements {
  check_in: string
  check_out: string
  guests: number
  pets: number
  total_budget: string
  currency: string
  min_bedrooms: number
  min_beds: number
  target_destination: Destination | null
  target_driving_minutes: string | number | null
  optional_preferences_text: string
}

export interface Destination {
  label: string
  coordinates: Coordinates | null
  confirmed_by_user: boolean
}

export interface Coordinates {
  latitude: string | number
  longitude: string | number
  precision: 'exact' | 'approximate' | 'unknown'
}

export interface DestinationCandidate {
  label: string
  coordinates: Coordinates
}

export interface DestinationCandidates {
  candidates: DestinationCandidate[]
  issues: { index: number; code: string }[]
}

export interface RouteEstimateOutcome {
  listing_id: string
  state: 'available' | 'unavailable'
  minutes: string | number | null
  km: string | number | null
  precision: 'exact' | 'approximate' | 'unknown' | null
  provider: string | null
  retrieved_at: string | null
  reason: string | null
}

export interface RouteEstimatesResult {
  revision: number
  outcomes: RouteEstimateOutcome[]
}

export interface Entry {
  listing_id: string
  original_url: string
  import_state: 'not_requested' | 'running' | 'succeeded' | 'manual_input_required' | 'failed'
  input_id: string | null
  input_revision: number | null
  input_source: InputSource | null
  extraction_state: ExtractionState
  review_state: ReviewState
  remote_cleanup_state: 'not_applicable' | 'pending' | 'deleted' | 'failed'
  failure: ProviderFailure | null
}

export interface Trip {
  trip_id: string
  revision: number
  requirements: Requirements
  entries: Entry[]
}

export interface ListingDetail {
  revision: number
  entry: Entry
  imported_facts: ListingFacts | null
  input: { input_id: string; source: Entry['input_source']; text: string } | null
}

export interface Issue {
  field: string
  message: string
}

interface ErrorBody {
  error?: { code: string; message: string; issues?: Issue[] }
}

export class RequestError extends Error {
  readonly code: string
  readonly issues: Issue[]

  constructor(message: string, code: string, issues: Issue[] = []) {
    super(message)
    this.code = code
    this.issues = issues
  }
}

const baseUrl = (import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000').replace(/\/+$/, '')
const trips = `${baseUrl}/api/v1/trips`
const tripPath = (tripId: string) => `${trips}/${encodeURIComponent(tripId)}`
const entryPath = (tripId: string, entryId: string) =>
  `${tripPath(tripId)}/listings/${encodeURIComponent(entryId)}`

async function request<T>(url: string, method = 'GET', body?: object): Promise<T> {
  let response: Response
  try {
    response = await fetch(url, {
      method,
      cache: 'no-store',
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new RequestError('Could not reach Staywise. Check that the local API is running and try again.', 'NETWORK')
  }

  const data = await response.json().catch(() => null)
  if (!response.ok || !data) {
    const error = (data as ErrorBody | null)?.error
    throw new RequestError(
      error?.message ?? 'Staywise returned an unexpected response. Try again.',
      error?.code ?? 'UNEXPECTED_RESPONSE',
      error?.issues,
    )
  }
  return data as T
}

export const api = {
  createTrip: (requirements: Requirements) => request<Trip>(trips, 'POST', requirements),
  getTrip: (tripId: string) => request<Trip>(tripPath(tripId)),
  updateTrip: (tripId: string, revision: number, changes: Partial<Requirements>) =>
    request<Trip>(tripPath(tripId), 'PATCH', { ...changes, expected_revision: revision }),
  destinationCandidates: (tripId: string, label: string) =>
    request<DestinationCandidates>(`${tripPath(tripId)}/destination-candidates`, 'POST', { label }),
  estimateRoutes: (tripId: string, revision: number) =>
    request<RouteEstimatesResult>(`${tripPath(tripId)}/route-estimates`, 'POST', { expected_revision: revision }),
  saveShortlist: (tripId: string, revision: number, urls: string[]) =>
    request<Trip>(`${tripPath(tripId)}/shortlist`, 'PUT', { expected_revision: revision, urls }),
  getListing: (tripId: string, entryId: string) =>
    request<ListingDetail>(entryPath(tripId, entryId)),
  saveText: (tripId: string, entryId: string, revision: number, text: string) =>
    request<ListingDetail>(`${entryPath(tripId, entryId)}/text`, 'POST', { expected_revision: revision, text }),
  importListing: (tripId: string, entryId: string, revision: number) =>
    request<ListingDetail>(`${entryPath(tripId, entryId)}/import`, 'POST', { expected_revision: revision }),
  getExtraction: (tripId: string, entryId: string, inputRevision: number) =>
    request<ExtractionView>(`${entryPath(tripId, entryId)}/extract?input_revision=${inputRevision}`),
  extract: (tripId: string, entryId: string, revision: number, inputRevision: number) =>
    request<ExtractionView>(`${entryPath(tripId, entryId)}/extract`, 'POST', {
      expected_revision: revision,
      expected_input_revision: inputRevision,
    }),
  getFacts: (tripId: string, entryId: string) =>
    request<ReviewView>(`${entryPath(tripId, entryId)}/facts`),
  saveFacts: (tripId: string, entryId: string, revision: number, inputRevision: number, choices: ReviewChoices) =>
    request<ReviewView>(`${entryPath(tripId, entryId)}/facts`, 'PATCH', {
      expected_revision: revision,
      expected_input_revision: inputRevision,
      ...choices,
    }),
  getPreferences: (tripId: string) => request<PreferencesView>(`${tripPath(tripId)}/preferences`),
  savePreferences: (tripId: string, revision: number, unionRevision: number, choices: string[]) =>
    request<PreferencesView>(`${tripPath(tripId)}/preferences`, 'PUT', {
      expected_revision: revision,
      union_revision: unionRevision,
      valued_amenities: choices,
    }),
  suggestPreferences: (tripId: string, revision: number, unionRevision: number, text: string) =>
    request<PreferenceSuggestionView>(`${tripPath(tripId)}/preferences/parse`, 'POST', {
      expected_revision: revision,
      union_revision: unionRevision,
      text,
    }),
  compare: (tripId: string) => request<ComparisonResult>(`${tripPath(tripId)}/compare`, 'POST'),
}
