# Data and API contracts

Field semantics define the target behavior. DTO nesting, API/ID shapes and storage layout below are proposals pending [approval](decisions.md). Keep DTOs, domain objects and ORM models separate.

## Trip requirements

| Field | Semantics |
|---|---|
| check_in / check_out | Required dates; checkout after check-in |
| guests | Integer ≥1; humans only |
| pets | Integer ≥0, default 0; separate from humans |
| total_budget | Required Decimal >0; entire stay including disclosed fees |
| currency | ISO currency code, default CAD; no initial FX |
| min_bedrooms / min_beds | Integers ≥0; default 0 means no minimum |
| required_amenities | Canonical identifiers; empty allowed |
| target_destination | Nonblank; required for location comparison |
| max_driving_minutes | Positive integer tolerance |
| travel_limit_type | required or preferred |
| optional_preferences_text | Free text; default empty |

Shortlist: 2–5 validated Airbnb room URLs, deduplicated across benign variations with original links retained. A separate shortlist endpoint is proposed. Specify how travel inputs are captured before travel evaluation is delivered.

## Listing facts and provenance

| Area | Facts when available; otherwise unknown |
|---|---|
| Identity | URL, optional title, source, extraction time, review state |
| Quote | Total versus nightly rate, currency, dates, human guests, disclosed fees/completeness, pet count/inclusion context |
| Sleeping | Maximum humans, bedrooms, beds, arrangements/type/count/room, sofa beds and stated privacy |
| Amenities | Canonical concept, source wording, present/absent/unknown/conditional and conditions |
| Pets | allowed/not_allowed/unknown, maximum count, restrictions, fee and quote inclusion |
| Cancellation | Stated free cancellation, deadline/timezone, penalties/refund terms, uncertainty |
| Location | Address/neighborhood label, legitimate/user-confirmed coordinates, exact/approximate/unknown precision |
| Provenance | Source evidence, user confirmation, review/correction history |

Unknown scalars are null. Preserve explicit absence and conditions. Keep uncommon concepts available for confirmed custom preferences.

Proposed fact shape:

```json
{
  "value": 4,
  "state": "known",
  "evidence_text": "Accommodates up to 4 guests",
  "source": "pasted_text",
  "confirmed_by_user": false
}
```

Evidence references the supplied input; matching excerpts alone do not prove support. Corrections use `source=user_edit` with edit provenance. Raw input, unreviewed drafts and reviewed snapshots remain distinct.

Proposed input sources: `url`, `pasted_text`, `authorized_import`, `fixture`. Proposed entry/import states: `pending`, `imported`, `manual_input_required`, `text_supplied`, `failed`. Extraction processing/complete/failed and review required/complete are separate. URL-only entries are never imported.

## Proposed storage

Trip owns requirements/shortlist. ListingEntry owns URL/status; ListingInput owns source/text/hash/time; ExtractionDraft references input and model/prompt versions; ListingSnapshot holds normalized reviewed facts, corrections and revision. Preferences retain wording/importance/confirmation; RouteEstimate retains coordinates, destination, km/minutes, precision, provider and time.

Use typed dates/enums, Decimal money and timezone-aware timestamps. JSON suits sparse nested facts. Comparison storage is optional; track versions and invalidate affected results on edits.

## Proposed API

UUID strings and `/api/v1` are proposals. Listing routes below are relative to `/trips/{trip_id}/listings/{listing_id}`.

| Method | Route | Behavior |
|---|---|---|
| POST | /trips | Create requirements |
| GET / PATCH | /trips/{trip_id} | Read/update trip; edits invalidate results |
| POST | /trips/{trip_id}/shortlist | Save URLs with per-entry states |
| POST | …/text | Save bounded pasted input |
| POST | …/extract | Produce reviewable draft |
| PATCH | …/facts | Save reviewed/corrected snapshot |
| POST | /trips/{trip_id}/preferences/parse | Return unconfirmed proposals |
| PUT | /trips/{trip_id}/preferences | Save confirmed preferences |
| POST | /trips/{trip_id}/compare | Recompute without LLM |

Text submission may extract synchronously; preserve distinct text-saved/extraction-failed outcomes. Malformed requests use 422; business errors have stable codes and actionable messages. OpenAPI/tests must match implemented contracts.

Results include per-entry eligibility, stable supported reasons/provenance, quoted versus comparable total, price-comparability, route/precision, cancellation, preference floor/ceiling and verification questions. Trip summaries include counts, cheapest confirmed eligible comparable option, pairwise trade-offs and prioritized unknowns.
