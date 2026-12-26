import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import ComparisonPanel from '../src/ComparisonPanel'
import { api } from '../src/api'
import type { ComparisonResult, ReviewView } from '../src/reviewTypes'
import type { Requirements, RouteEstimateOutcome, Trip } from '../src/api'

vi.mock('../src/api', () => ({
  api: {
    destinationCandidates: vi.fn(),
    getFacts: vi.fn(),
    compare: vi.fn(),
  },
  RequestError: class RequestError extends Error {},
}))

const listingIds = ['listing-one', 'listing-two']

function tripWith(requirements: Partial<Requirements> = {}): Trip {
  return {
    trip_id: 'trip-test',
    revision: 1,
    requirements: {
      check_in: '2027-06-01', check_out: '2027-06-03', guests: 2, pets: 0,
      total_budget: '1000.00', currency: 'CAD', min_bedrooms: 1, min_beds: 2,
      target_destination: null, target_driving_minutes: null, optional_preferences_text: '',
      ...requirements,
    },
    entries: listingIds.map((listing_id, index) => ({
      listing_id,
      original_url: `https://www.airbnb.com/rooms/${index + 1}`,
      import_state: 'not_requested', input_id: `input-${index + 1}`, input_revision: 1,
      input_source: 'pasted_text', extraction_state: 'succeeded', review_state: 'complete',
      remote_cleanup_state: 'not_applicable', failure: null,
    })),
  }
}

function comparisonResult(revision = 1): ComparisonResult {
  return {
    trip_id: 'trip-test', basis_revision: revision, leader_ids: [],
    listings: listingIds.map((listing_id, index) => ({
      listing_id,
      original_url: `https://www.airbnb.com/rooms/${index + 1}`,
      eligibility: 'eligible', snapshot_revision: index + 1,
      price_comparable: true,
      quoted_total: { amount: index === 0 ? '900.00' : '1000.00', currency: 'CAD', fact_status: 'supported' },
      comparable_total: index === 0 ? '900.00' : '1000.00',
      components: {
        price: { status: 'known', value: '60.00', matched: null, unresolved: null, basis: { target: '1000', currency: 'CAD' } },
        driving: { status: 'unknown', value: null, matched: null, unresolved: null, basis: { target: 60 } },
        amenities: { status: 'known', value: '100.00', matched: 1, unresolved: 0, basis: { selected: 1 } },
      },
      overall: null, recommendation: null, route: null, reasons: [], verification_questions: [],
    })),
  }
}

function reviewFor(listingIndex: number): ReviewView {
  const fact = (value: number) => ({
    state: 'known', value, conditions: null, source: 'user_edit', input_id: null,
    evidence_text: null, json_pointer: null, confirmed_by_user: false, support_validated: true,
    edited_at: null, prior_snapshot_revision: null, explanation: null,
  })
  return {
    revision: 1, listing_id: listingIds[listingIndex], input_id: `input-${listingIndex + 1}`,
    input_revision: 1, review_state: 'complete', reviewed_at: null, draft_attempt_id: null,
    snapshot: {
      snapshot_revision: listingIndex + 1,
      beds: fact(listingIndex + 2), bedrooms: fact(listingIndex + 1), max_humans: fact(4),
      cancellation: { ...fact(1), value: 'Flexible cancellation terms' },
    },
  } as ReviewView
}

function ComparisonHarness({ estimateRoutes = vi.fn(async () => ({ outcomes: [] as RouteEstimateOutcome[] })) }: {
  estimateRoutes?: () => Promise<{ outcomes: RouteEstimateOutcome[] }>
}) {
  const [trip, setTrip] = useState(tripWith())
  async function updateTravel(changes: Partial<Requirements>) {
    const updated = { ...trip, revision: trip.revision + 1, requirements: { ...trip.requirements, ...changes } }
    setTrip(updated)
    return updated
  }
  return <ComparisonPanel trip={trip} reloads={0} needsReload={false} busy={false}
    onUpdateTravel={updateTravel} onEstimateRoutes={estimateRoutes} />
}

describe('driving and pairwise comparison UI', () => {
  beforeEach(() => {
    vi.mocked(api.destinationCandidates).mockResolvedValue({
      candidates: [{ label: 'Waterloo, Ontario', coordinates: { latitude: 43.46, longitude: -80.52, precision: 'unknown' } }],
      issues: [],
    })
    vi.mocked(api.compare).mockImplementation(async () => comparisonResult(2))
    vi.mocked(api.getFacts).mockImplementation(async (_tripId, listingId) =>
      reviewFor(listingIds.indexOf(listingId))
    )
  })

  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
  })

  it('saves a selected destination and target, requests estimates, then recomputes without hiding route precision', async () => {
    const estimateRoutes = vi.fn(async () => ({ outcomes: listingIds.map((listing_id) => ({
      listing_id, state: 'available' as const, minutes: 35, km: 8.2, precision: 'unknown' as const,
      provider: 'test-provider', retrieved_at: '2027-05-01T12:00:00Z', reason: null,
    })) }))
    render(<ComparisonHarness estimateRoutes={estimateRoutes} />)

    fireEvent.change(screen.getByLabelText('Destination'), { target: { value: 'Waterloo' } })
    fireEvent.click(screen.getByRole('button', { name: 'Find destination' }))
    fireEvent.click(await screen.findByLabelText(/Waterloo, Ontario/))
    fireEvent.change(screen.getByLabelText('Driving target (minutes)'), { target: { value: '60' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save driving settings' }))

    expect(await screen.findByText('Driving settings saved.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Get driving estimates' }))
    expect(await screen.findAllByText((_, element) => Boolean(
      element?.tagName === 'LI' && element.textContent?.includes('Estimated 35 min')
        && element.textContent.includes('8.2 km'),
    ))).toHaveLength(2)
    expect(screen.getAllByText(/unknown coordinates/)).toHaveLength(2)
    expect(estimateRoutes).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(api.compare).toHaveBeenCalledTimes(1))
  })

  it('compares two listings and keeps unknown driving and overall values qualified without requesting routes', async () => {
    const estimateRoutes = vi.fn(async () => ({ outcomes: [] as RouteEstimateOutcome[] }))
    vi.mocked(api.compare).mockResolvedValue(comparisonResult(1))
    render(<ComparisonHarness estimateRoutes={estimateRoutes} />)

    fireEvent.click(screen.getByRole('button', { name: 'Compare listings' }))

    await waitFor(() => expect(screen.getAllByText(/Unavailable until every applicable score component is known/)).toHaveLength(2))
    expect(await screen.findByText('Comparable price')).toBeTruthy()
    expect(await screen.findByText('Estimated driving')).toBeTruthy()
    expect(await screen.findByText('Sleeping')).toBeTruthy()
    expect(await screen.findByText('Selected amenities')).toBeTruthy()
    expect(await screen.findByText(/Listing 1: Unknown/)).toBeTruthy()
    expect(api.compare).toHaveBeenCalledTimes(1)
    expect(estimateRoutes).not.toHaveBeenCalled()
  })

  it('keeps the saved destination, target and earlier estimates after a refresh error', async () => {
    const outcomes = listingIds.map((listing_id) => ({
      listing_id, state: 'available' as const, minutes: 35, km: 8.2, precision: 'unknown' as const,
      provider: 'test-provider', retrieved_at: '2027-05-01T12:00:00Z', reason: null,
    }))
    const estimateRoutes = vi.fn()
      .mockResolvedValueOnce({ outcomes })
      .mockRejectedValueOnce(new Error('The routing provider rejected the refresh.'))
    render(<ComparisonHarness estimateRoutes={estimateRoutes} />)

    fireEvent.change(screen.getByLabelText('Destination'), { target: { value: 'Waterloo' } })
    fireEvent.click(screen.getByRole('button', { name: 'Find destination' }))
    fireEvent.click(await screen.findByLabelText(/Waterloo, Ontario/))
    fireEvent.change(screen.getByLabelText('Driving target (minutes)'), { target: { value: '60' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save driving settings' }))
    expect(await screen.findByText('Driving settings saved.')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Get driving estimates' }))
    expect(await screen.findAllByText(/Estimated 35 min/)).toHaveLength(2)
    fireEvent.click(screen.getByRole('button', { name: 'Refresh driving estimates' }))

    expect((await screen.findByRole('alert')).textContent).toContain('The routing provider rejected the refresh.')
    expect((screen.getByLabelText('Destination') as HTMLInputElement).value).toBe('Waterloo, Ontario')
    expect((screen.getByLabelText('Driving target (minutes)') as HTMLInputElement).value).toBe('60')
    expect(screen.getAllByText(/Estimated 35 min/)).toHaveLength(2)
    expect(estimateRoutes).toHaveBeenCalledTimes(2)
  })
})
