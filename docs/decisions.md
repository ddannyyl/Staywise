# Decisions

Record consequential approved choices with alternatives, rationale and consequences. Keep behavior in its owning specification; proposals require approval before becoming contracts.

## Approved direction

| Choice | Rationale / consequence |
|---|---|
| URL-first shortlist with per-entry paste fallback | Independent saved candidates remain useful without authorized import. |
| LLM proposals, user review, deterministic comparison | Extraction uncertainty stays separate from reproducible decisions. |
| Eligibility and supported trade-offs; no overall score | Optional benefits cannot offset hard failures or unresolved critical facts. |
| Human/pet counts and trip-matched total quotes | Avoid misleading capacity, policy and price comparisons. |
| Required basics plus confirmed optional preferences; cancellation as flexibility | Preserve user intent without universal amenity values or refund guarantees. |
| Local Python/React stack; HeiGIT/openrouteservice for driving | Prove a small offline-testable workflow before broader infrastructure. |

## Open approvals

- **Contracts:** DTO/API/ID shapes, revision/retention/cache policy; see [proposals](data-contracts.md).
- **Preferences:** importance weights and coverage semantics; see [proposed rules](decision-engine.md#optional-preferences).
- **Cancellation:** category thresholds, timezones and partial-day handling; see [proposed rules](decision-engine.md#cancellation).
- **Travel:** approximate/near-threshold uncertainty policy; invent no margin.
- **Form:** exact required-amenity checkbox set.
- **Live extraction:** provider/model, cost and environment configuration.

Adapter names and simple synchronous plumbing are reversible details. Provider permission, keys, quotas and usable coordinates are external dependencies, not assumed access.
