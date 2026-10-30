# Product requirements — Staywise (weekend MVP)

## Product thesis
A traveler has already shortlisted 2–5 rental listings. Staywise answers: **Which listings actually fit my trip, what am I paying for, and what must I verify before booking?** It does not help discover inventory or make reservations.

## Primary persona and job to be done
A trip organizer comparing Airbnb-style rentals for a small group. They have limited time, several open listing pages, and requirements that generic search filters do not fully capture (bed arrangements, a specific budget, required amenities, guest-specific price quote).

**JTBD:** "When I have a few candidate stays, help me eliminate dealbreakers, spot uncertain information, and explain trade-offs so I can choose confidently without building a spreadsheet."

## User problems, ordered by importance
1. Comparing inconsistent, scattered listing facts is tedious.
2. Headline price or captured quote may not match the intended dates/guest count.
3. Maximum occupancy does not mean a suitable sleeping arrangement.
4. Required amenities may be explicitly absent, conditional, or simply unmentioned.
5. A single opaque "best" ranking hides why a choice is recommended.

## MVP workflow
1. **Define trip:** check-in/check-out, guest count, budget and currency, required amenities, basic sleeping requirements (e.g., minimum separate beds or bedrooms).
2. **Add 2–5 listings:** paste listing page text; optionally record source URL as a reference only.
3. **Extract draft facts:** name, max guests, quoted dates/guests/total/currency, bedroom/bed counts or described sleeping spaces, key amenities, basic cancellation statement if present, and source excerpts.
4. **Review:** user can correct fields and confirm values. Missing facts stay unknown; do not silently fill them.
5. **Compare:** eligibility status, quoted total only when comparable, price deltas, reasons, and questions to verify.
6. **Explore:** edit requirements and rerun deterministic checks without another extraction call.

## P0 acceptance criteria
- [ ] Compare at least two and at most five listing snapshots for one trip.
- [ ] Reject invalid dates, negative prices, invalid guest counts, and malformed extraction payloads.
- [ ] Preserve distinction among present, absent, conditional, and unknown amenities.
- [ ] Do not treat max capacity as quoted guest count.
- [ ] Flag mismatch in dates, guest count, or currency before comparing quoted totals.
- [ ] Explicit failure of a hard requirement makes a listing ineligible.
- [ ] Missing critical information yields needs-verification rather than an assumed pass.
- [ ] Basic sleeping fit uses actual known bed/room information, not only maximum occupancy.
- [ ] Show human-readable reasons and what users should verify.
- [ ] User can edit extracted fields; the comparison uses the corrected snapshot.
- [ ] Working API, minimal web flow, persistence, deterministic tests, and reproducible demo fixtures.

## Status semantics
- **Eligible:** all evaluated hard constraints pass and all critical comparison inputs are verified.
- **Needs verification:** no known hard failure, but one or more critical facts are unknown, conditional, or a quote is not comparable.
- **Ineligible:** at least one hard requirement is explicitly violated. Show all reasons, even if other fields are unknown.

## Examples of product behavior
- "Sleeps 4" with a price quote for 1 guest → capacity can pass; **price comparability fails verification**.
- Wi-Fi not mentioned → **unknown**, not "no Wi-Fi".
- Pool explicitly seasonal → **conditional**, not unconditionally available.
- Property under budget but with too few separate beds → **ineligible** if separate beds are required.
- Listing B costs $80 more than A and confirms two required amenities A leaves unknown → show the trade-off, not an unsupported claim that B is objectively best.

## Metrics
**Product (qualitative, weekend scale):** can a tester complete a 3-listing comparison; what was confusing; did the system surface a missed dealbreaker; number of corrections needed; rough time to a decision. Small informal tests do not establish product-market fit.

**Engineering (quantitative):** field-level extraction accuracy, unknown/absent classification, unsupported-claim rate, constraint accuracy, latency, and approximate model cost per listing. Report actual results only.

## Explicit non-goals
- Search or recommendation across Airbnb's entire inventory.
- Fetching arbitrary Airbnb URLs, scraping, or circumventing access controls.
- Real-time pricing, booking, payments, availability, or guarantees of refund.
- Detailed maps, transit-time estimates, collaborative voting, accounts, and sophisticated design system.
- Universal amenity ontology, review sentiment, ML price prediction, or automatic host-trust scores.

## Product principles
- **Trust over completeness:** unknown is preferable to invented certainty.
- **User agency:** review/correct extraction; no black-box final decision.
- **Relevance:** focus on the few constraints that affect booking decisions.
- **Low friction:** paste once, review once, compare repeatedly.
