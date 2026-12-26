import type { Amenity, Coordinates, Fact, ListingFacts, ReviewEdit } from './reviewTypes'

type Section = 'Listing and sleeping' | 'Quote' | 'Pets' | 'Amenities' | 'Cancellation and location'
type ValueKind = 'text' | 'count' | 'money' | 'date' | 'currency' | 'boolean' | 'option' | 'coordinates' | 'amenity'

export interface FactField {
  path: string
  label: string
  section: Section
  kind: ValueKind
  minimum?: number
  options?: string[]
}

export type Observation = Fact | Amenity

const completeness = ['complete', 'incomplete', 'unknown']
const fixedFields: FactField[] = [
  { path: 'title', label: 'Listing title', section: 'Listing and sleeping', kind: 'text' },
  { path: 'max_humans', label: 'Maximum human guests', section: 'Listing and sleeping', kind: 'count', minimum: 1 },
  { path: 'bedrooms', label: 'Bedrooms', section: 'Listing and sleeping', kind: 'count' },
  { path: 'beds', label: 'Beds', section: 'Listing and sleeping', kind: 'count' },
  { path: 'quote.total', label: 'Whole-stay quote total', section: 'Quote', kind: 'money' },
  { path: 'quote.nightly_rate', label: 'Nightly rate', section: 'Quote', kind: 'money' },
  { path: 'quote.currency', label: 'Quote currency', section: 'Quote', kind: 'currency' },
  { path: 'quote.check_in', label: 'Quote check-in', section: 'Quote', kind: 'date' },
  { path: 'quote.check_out', label: 'Quote checkout', section: 'Quote', kind: 'date' },
  { path: 'quote.guests', label: 'Human guests on the quote', section: 'Quote', kind: 'count', minimum: 1 },
  { path: 'quote.pets', label: 'Pets on the quote', section: 'Quote', kind: 'count' },
  { path: 'quote.fee_completeness', label: 'Fee completeness', section: 'Quote', kind: 'option', options: completeness },
  { path: 'quote.pet_fee_applicability', label: 'Pet fee in quoted total', section: 'Quote', kind: 'option',
    options: ['included', 'excluded', 'not_applicable', 'unknown'] },
  { path: 'pets.allowed', label: 'Pets allowed', section: 'Pets', kind: 'boolean' },
  { path: 'pets.max_count', label: 'Maximum pets', section: 'Pets', kind: 'count' },
  { path: 'pets.restrictions', label: 'Pet restrictions', section: 'Pets', kind: 'text' },
  { path: 'pets.fee', label: 'Pet fee', section: 'Pets', kind: 'money' },
  { path: 'pets.fee_currency', label: 'Pet fee currency', section: 'Pets', kind: 'currency' },
  { path: 'amenity_completeness', label: 'Amenity list completeness', section: 'Amenities', kind: 'option', options: completeness },
  { path: 'cancellation', label: 'Cancellation terms', section: 'Cancellation and location', kind: 'text' },
  { path: 'location_label', label: 'Location description', section: 'Cancellation and location', kind: 'text' },
  { path: 'coordinates', label: 'Listing coordinates', section: 'Cancellation and location', kind: 'coordinates' },
]

export const factSections: Section[] = ['Listing and sleeping', 'Quote', 'Pets', 'Amenities', 'Cancellation and location']

export function conceptLabel(id: string): string {
  if (id === 'wifi') return 'Wi-Fi'
  const text = id.replace(/[_-]+/g, ' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

export function observationLabel(value: string): string {
  const text = value.replaceAll('_', ' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

export function fieldForPath(path: string): FactField | undefined {
  if (path.startsWith('amenities.')) {
    return { path, label: conceptLabel(path.slice('amenities.'.length)), section: 'Amenities', kind: 'amenity' }
  }
  if (path.startsWith('sleeping_arrangements.')) {
    return {
      path, label: 'Sleeping arrangement ' + (Number(path.split('.')[1]) + 1),
      section: 'Listing and sleeping', kind: 'text',
    }
  }
  return fixedFields.find((field) => field.path === path)
}

export function observationAt(facts: ListingFacts | null, path: string): Observation | undefined {
  if (!facts) return
  const [section, field] = path.split('.')
  if (section === 'amenities') return facts.amenities[field]
  if (section === 'sleeping_arrangements') return facts.sleeping_arrangements[Number(field)]
  if (section === 'quote') return facts.quote[field as keyof ListingFacts['quote']]
  if (section === 'pets') return facts.pets[field as keyof ListingFacts['pets']]
  return facts[section as Exclude<keyof ListingFacts, 'amenities' | 'sleeping_arrangements' | 'quote' | 'pets'>]
}

export function reviewFields(
  candidate: ListingFacts | null,
  saved: ListingFacts | null,
  editPaths: string[],
): FactField[] {
  const fields = [...fixedFields]
  const paths = new Set(editPaths)
  for (const facts of [candidate, saved]) {
    if (!facts) continue
    for (const id of Object.keys(facts.amenities)) paths.add('amenities.' + id)
    facts.sleeping_arrangements.forEach((_, index) => paths.add('sleeping_arrangements.' + index))
  }
  for (const path of paths) {
    if (fixedFields.some((field) => field.path === path)) continue
    const field = fieldForPath(path)
    if (field) fields.push(field)
  }
  return fields
}

export function observationText(observation: Observation): string {
  const { state, conditions } = observation
  if (!('value' in observation) || observation.value === null) {
    return [observationLabel(state), conditions].filter(Boolean).join(' · ')
  }
  const { value } = observation
  let display: string
  if (typeof value === 'object') {
    display = [value.latitude, value.longitude, value.precision + ' precision'].join(', ')
  } else if (typeof value === 'boolean') {
    display = value ? 'Yes' : 'No'
  } else {
    display = value === '' ? 'None explicitly stated' : String(value)
  }
  return state === 'known' ? display : [observationLabel(state), display, conditions].filter(Boolean).join(' · ')
}

export interface EditDraft {
  state: ReviewEdit['state']
  value: string
  conditions: string
  evidence: string
  explanation: string
  coordinates: Coordinates
}

export function newEdit(field: FactField, baseline?: Observation): EditDraft {
  const observed = baseline && 'value' in baseline ? baseline.value : null
  return {
    state: baseline?.state ?? (field.kind === 'amenity' ? 'present' : 'known'),
    value: observed === null || typeof observed === 'object' ? '' : String(observed),
    conditions: baseline?.conditions ?? '',
    evidence: '',
    explanation: '',
    coordinates: observed && typeof observed === 'object'
      ? observed
      : { latitude: '', longitude: '', precision: 'unknown' },
  }
}

export function prepareEdit(field: FactField, edit: EditDraft): ReviewEdit {
  const choice: ReviewEdit = { state: edit.state }
  if (edit.explanation.trim()) choice.explanation = edit.explanation
  if (edit.evidence.trim()) choice.evidence_text = edit.evidence
  if (edit.state === 'conditional') {
    if (!edit.conditions.trim()) throw new Error(field.label + ' needs a description of the conditions.')
    choice.conditions = edit.conditions
  }
  if (field.kind === 'amenity' || (edit.state !== 'known' && edit.state !== 'conditional')) return choice

  const value = edit.value.trim()
  if (field.kind === 'coordinates') {
    const { latitude, longitude } = edit.coordinates
    if (edit.state === 'conditional' && !latitude && !longitude) return choice
    if (!latitude.trim() || !longitude.trim()) throw new Error('Enter both latitude and longitude.')
    choice.value = edit.coordinates
  } else if (edit.state === 'conditional' && !value) {
    return choice
  } else if (field.kind === 'count') {
    const count = Number(value)
    if (!/^\d+$/.test(value) || count < (field.minimum ?? 0) || count > 2_147_483_647) {
      throw new Error(field.label + ' needs a valid whole number.')
    }
    choice.value = count
  } else if (field.kind === 'boolean') {
    if (!value) throw new Error('Choose whether pets are allowed.')
    choice.value = value === 'true'
  } else {
    if (!value && field.path !== 'pets.restrictions') throw new Error('Enter a value for ' + field.label.toLowerCase() + '.')
    choice.value = value
  }
  return choice
}
