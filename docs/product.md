# Staywise product

Staywise helps travelers compare 2–5 shortlisted Airbnb stays against their actual trip. The result explains dealbreakers, comparable prices, trade-offs and unknowns without an opaque overall score.

## Workflow

1. **Set requirements:** dates, human guests, separate pet count, total budget/currency, sleeping minima and required amenities. Capture destination, driving tolerance and whether it is required or preferred. Uncommon extras go in free text.
2. **Save URLs:** each candidate becomes an independent entry. Authorized import may supply details; otherwise accept pasted listing text and checkout quote per entry. One failure preserves the others.
3. **Extract and review:** an LLM proposes structured facts with snippets. Users inspect quote context, sleeping, amenities, pets, cancellation and location, then save corrections with separate provenance.
4. **Confirm travel and preferences:** confirm the destination and usable listing coordinates; preserve approximate precision. Parsed optional features/importance require confirmation before scoring.
5. **Compare:** deterministic rules produce eligible, ineligible or needs_verification, reasons and verification questions. Identify the cheapest confirmed eligible, price-comparable option when one exists; explain supported differences without inventing dollar valuations.
6. **Adjust:** change requirements and recompute from saved facts without re-extraction.

Driving is the initial mode. Use a small required-amenity checkbox set, with its exact contents subject to [approval](decisions.md); optional extras remain text. No broad price-versus-comfort ranking step.

Results retain every entry and its original link. Show comparable totals or quote warnings, capacity, beds/bedrooms, amenity and pet failures/unknowns, driving minutes/km with precision, cancellation facts and preference coverage. Loading, per-entry errors and unavailable providers must preserve entered text and corrections.

Field semantics live in [contracts](data-contracts.md); eligibility and uncertainty rules live in the [decision engine](decision-engine.md).

## Acceptance checklist

Mark items complete only with demonstrated behavior and recorded checks. Task assignments and worktree scheduling belong in private planning.

### Milestone 1: saved review and comparison

- [ ] Persist validated trip requirements and 2–5 independent URL entries; demonstrate three.
- [ ] Per-entry paste fallback and bounded extraction/retry/manual recovery preserve other entries.
- [ ] Keep raw input, validated extraction draft and reviewed snapshot distinct; persist corrections with user-edit provenance and reload them.
- [ ] Compare quote dates/humans/currency/fees/pet applicability, human capacity, beds/bedrooms, pets and required amenities with honest unknowns and stable supported reasons.
- [ ] Complete the minimal UI through comparison and requirement edits; recomputation invokes no extraction.
- [ ] Run meaningful offline rule/API tests and a reproducible synthetic demo. Label fake extraction separately from a live LLM check.

### Milestone 2: value dimensions and evaluation

- [ ] Confirm destination and obtain driving estimates through HeiGIT/openrouteservice, with offline mocks, precision, required/preferred tolerance and outage recovery.
- [ ] Preserve cancellation facts and classify only under approved thresholds/time semantics.
- [ ] Parse and confirm optional preferences before deterministic unknown-aware coverage.
- [ ] Explain pairwise comparable price, travel, sleeping, cancellation and feature differences.
- [ ] Evaluate 5–10 labeled fixtures with a runnable benchmark, actual results, accurate setup instructions and known limits.

Milestone 1 is useful without live import/routing. Full local MVP acceptance includes an offline travel path and live estimates when usable coordinates, key and service are available. Required unresolved travel remains qualified.

## Boundaries

Stretch: authorized enrichment when access exists, confirmed feature discovery, adjustable pins/maps, richer sleeping/privacy analysis, multi-destination/transit routes, currency conversion, multi-trip UX, deployment and polish.

Excluded initially: inventory/hotel search, unauthorized fetching, booking/payments, authentication, group collaboration, live pricing, exact refunds, PDF export, vector databases, agent frameworks, background jobs and production infrastructure. An optional small map must not displace the core workflow or evaluation.
