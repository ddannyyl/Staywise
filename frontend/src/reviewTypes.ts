export type InputSource = 'pasted_text' | 'apify_import' | 'fixture'
export type ReviewState = 'not_ready' | 'required' | 'complete' | 'stale'
export type ExtractionState = 'not_requested' | 'running' | 'succeeded' | 'failed' | 'blocked'

export interface ProviderFailure {
  code: string
  message: string
  recovery: string[]
}

export interface Coordinates {
  latitude: string
  longitude: string
  precision: 'exact' | 'approximate' | 'unknown'
}

export interface Provenance {
  source: InputSource | 'user_edit' | null
  input_id: string | null
  evidence_text: string | null
  json_pointer: string | null
  confirmed_by_user: boolean
  support_validated: boolean
  edited_at: string | null
  prior_snapshot_revision: number | null
  explanation: string | null
}

export type ScalarState = 'known' | 'unknown' | 'conditional' | 'conflicting'
export type AmenityState = Exclude<ScalarState, 'known'> | 'present' | 'absent'
export type FactValue = string | number | boolean | Coordinates

export interface Fact extends Provenance {
  state: ScalarState
  value: FactValue | null
  conditions: string | null
}

export interface Amenity extends Provenance {
  state: AmenityState
  conditions: string | null
  source_wording: string | null
}

export interface ListingFacts {
  title: Fact
  max_humans: Fact
  bedrooms: Fact
  beds: Fact
  sleeping_arrangements: Fact[]
  quote: Record<'total' | 'nightly_rate' | 'currency' | 'check_in' | 'check_out' |
    'guests' | 'pets' | 'fee_completeness' | 'pet_fee_applicability', Fact>
  pets: Record<'allowed' | 'max_count' | 'restrictions' | 'fee' | 'fee_currency', Fact>
  amenities: Record<string, Amenity>
  amenity_completeness: Fact
  cancellation: Fact
  location_label: Fact
  coordinates: Fact
}

interface ReviewedSnapshot extends ListingFacts {
  input_id: string
  input_revision: number
  snapshot_revision: number
}

export interface ReviewView {
  revision: number
  listing_id: string
  input_id: string | null
  input_revision: number | null
  review_state: ReviewState
  snapshot: ReviewedSnapshot | null
  reviewed_at: string | null
  draft_attempt_id: string | null
}

export interface ExtractionView {
  revision: number
  input_id: string
  input_revision: number
  is_current_input: boolean
  extraction_state: ExtractionState
  attempt: { attempt_id: string; failure: ProviderFailure | null } | null
  draft_attempt_id: string | null
  draft: { model_version: string; prompt_version: string; facts: ListingFacts } | null
}

export interface ReviewEdit {
  state: ScalarState | AmenityState
  value?: FactValue
  conditions?: string
  evidence_text?: string
  explanation?: string
}

export interface ReviewChoices {
  draft_attempt_id?: string
  confirm_paths: string[]
  edits: Record<string, ReviewEdit>
}

export interface AmenityOption {
  id: string
  label: string
}

export interface PreferencesView {
  revision: number
  union_revision: number
  review_complete: boolean
  amenities: AmenityOption[]
  valued_amenities: string[]
  missing_selected_amenities: string[]
  optional_preferences_text: string
}

export interface PreferenceSuggestionView {
  revision: number
  union_revision: number
  confirmed: false
  suggested_amenities: string[]
  failure: ProviderFailure | null
}

export type ComponentName = 'amenities' | 'price' | 'driving'

interface ScoreComponent {
  status: 'known' | 'unknown'
  value: string | null
  matched: number | null
  unresolved: number | null
  basis: Record<string, string | number | null>
}

interface ComparisonCheck {
  code: string
  fact_path: string
  severity: 'confirmed' | 'failure' | 'unknown' | 'warning'
  message: string
  provenance: Provenance | null
  conditions: string | null
}

export interface ListingComparison {
  listing_id: string
  original_url: string
  eligibility: 'eligible' | 'needs_verification' | 'ineligible'
  snapshot_revision: number | null
  price_comparable: boolean
  quoted_total: { amount: string; currency: string | null; fact_status: 'supported' | 'unverified' } | null
  comparable_total: string | null
  components: Partial<Record<ComponentName, ScoreComponent>>
  overall: string | null
  recommendation: 'leader' | 'co_leader' | null
  route: RouteEstimate | null
  reasons: ComparisonCheck[]
  verification_questions: string[]
}

export interface RouteEstimate {
  state: 'not_requested' | 'available' | 'unavailable' | 'stale'
  minutes: string | null
  km: string | null
  origin: { latitude: string; longitude: string; precision: 'exact' | 'approximate' | 'unknown' } | null
  destination: { latitude: string; longitude: string; precision: 'exact' | 'approximate' | 'unknown' } | null
  profile: 'driving'
  is_estimate: true
  traffic_adjusted: false
  provider: string | null
  retrieved_at: string | null
}

export interface ComparisonResult {
  trip_id: string
  basis_revision: number
  leader_ids: string[]
  listings: ListingComparison[]
}
