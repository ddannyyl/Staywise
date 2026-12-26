import type { Requirements } from './api'

interface Props {
  url: string
  requirements: Requirements
  text?: string
}

export default function QuoteContext({ url, requirements, text = '' }: Props) {
  const room = /^https:\/\/(?:www\.)?airbnb\.(ca|com)\/rooms\/(\d+)\/?(?:[?#].*)?$/i.exec(url.trim())
  if (!room) return null

  const { check_in, check_out, guests, pets, currency } = requirements
  const query = new URL(url.trim()).searchParams
  const differences = new Set<string>()
  function compare(source: string, start: string | null, end: string | null, count: string | null) {
    const detail: string[] = []
    if (start && start !== check_in && /^\d{4}-\d{2}-\d{2}$/.test(start)) detail.push('check-in ' + start)
    if (end && end !== check_out && /^\d{4}-\d{2}-\d{2}$/.test(end)) detail.push('checkout ' + end)
    if (count && /^\d+$/.test(count) && Number(count) !== guests) {
      detail.push(count + (Number(count) === 1 ? ' guest' : ' guests'))
    }
    if (detail.length) differences.add(source + ' shows ' + detail.join(', ') + '.')
  }

  const adults = query.get('adults')
  const children = query.get('children') ?? '0'
  const count = adults && /^\d+$/.test(adults) && /^\d+$/.test(children)
    ? String(Number(adults) + Number(children)) : null
  compare('The link', query.get('check_in'), query.get('check_out'), query.get('guests') ?? count)
  // Read only explicit booking blocks. Room capacity and review dates are unrelated.
  const booking = /check[- ]?in\s+(\d{4}-\d{2}-\d{2})\s+check[- ]?out\s+(\d{4}-\d{2}-\d{2})(?:\s+guests?\s+(\d+)\s+guests?\b)?/gi
  for (const match of text.matchAll(booking)) {
    compare('The pasted quote', match[1], match[2], match[3] ?? null)
  }
  if (!differences.size) return null

  const fresh = new URL('https://www.airbnb.' + room[1].toLowerCase() + '/rooms/' + room[2])
  fresh.search = new URLSearchParams({
    check_in, check_out, adults: String(guests), pets: String(pets), currency,
  }).toString()
  return (
    <div className="notice notice-warning">
      <strong>Check the quote before using its price.</strong>
      <p>{[...differences].join(' ')}</p>
      <p>Your trip is {check_in} to {check_out} for {guests} {guests === 1 ? 'guest' : 'guests'}.</p>
      <a href={fresh.href} target="_blank" rel="noopener noreferrer">Open Airbnb with trip details</a>
      <p>Verify the dates, group and total on Airbnb, then paste the updated quote.</p>
    </div>
  )
}
