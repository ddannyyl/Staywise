# Deterministic decision engine

Pure Python consumes saved requirements, reviewed/qualified facts, confirmed preferences and usable routes. Comparison never calls an LLM or provider.

## Eligibility

- **ineligible:** at least one confirmed hard violation.
- **needs_verification:** no confirmed violation, but a hard requirement or essential quote fact is unresolved.
- **eligible:** every applicable hard requirement and essential price fact is confirmed satisfied.

Failure takes precedence over uncertainty, then eligibility. Report stable reasons with messages and source/user-edit provenance. Unreviewed drafts cannot silently become confirmed facts; optional benefits never offset hard failures.

| Check | Rule |
|---|---|
| Quote | Match dates, human guests and currency. Require an actual total with verified fee completeness and pet applicability. Missing/mismatched context blocks price comparability and budget pass. |
| Budget | Verified comparable total above budget fails. Never extrapolate unrelated nightly rates, infer quote guests from occupancy, double-count included fees or silently convert currencies. |
| Capacity | Known maximum humans below requested humans fails; missing needs verification. Pets are separate. |
| Sleeping | Enforce requested beds/bedrooms minima; insufficient fails, missing needs verification. Occupancy does not establish sleeping fit. |
| Required amenities | Present passes; explicit absence fails; unmentioned/unknown/unresolved conditions need verification. |
| Pets | Zero skips policy checks. Positive counts: prohibition or insufficient allowed count fails; unknown acceptance, restrictions/conditions or fee applicability needs verification. |
| Driving | A trusted usable route above a required limit fails; ≤ tolerance can pass subject to precision. Missing required travel needs verification. Preferred limits create trade-offs only. |

A captured quote does not guarantee final checkout price. Unknown fees are never zero.

## Travel uncertainty

Use driving estimates tied to the confirmed destination and listing coordinates. Preserve provider/time/precision; a confirmed approximate pin remains approximate, not a door-to-door address.

Approximate/near-threshold estimates must not produce a false confident pass. The exact policy/margin requires approval. Missing routes/outages leave other comparisons usable while required travel remains unresolved. Clearly label offline mocks.

## Cancellation

Cancellation describes flexibility, not an initial hard requirement or guaranteed refund. Preserve explicit facts/deadline/timezone/penalties; ambiguous or unsupported terms remain unknown.

**Proposed, not approved:** confirmed full free-cancellation cutoff ≤2 days before check-in -> highly_flexible; 3–14 -> moderately_flexible; >14 -> restrictive. Explicit nonrefundability/material limits can support restrictive. Thresholds, timezone and partial-day semantics require agreement before classification. Do not infer missing timezones or refund amounts.

## Optional preferences

User text -> concept/importance proposals with original wording -> explicit confirmation -> supported fact matching -> deterministic coverage. Discovered features cannot score until confirmed.

**Proposed weights:** valued=3, nice_to_have=1; unrequested features excluded. For total requested weight W, confirmed present weight P and unresolved weight U:

- Floor = 100 × P / W.
- Ceiling = 100 × (P + U) / W.
- Absent contributes zero; unknown/conditional stays in U.
- W=0 -> null/not_applicable.

Under those proposed weights, present BBQ (3) plus unknown hot tub (1) gives 75–100% preference coverage. This is not quality, money or eligibility; weights/coverage policy require approval.

## Value summary

Keep excluded/uncertain candidates visible. Among confirmed eligible price-comparable options, identify the cheapest and explain supported premiums, driving differences, sleeping fit, cancellation facts and optional coverage. If none is eligible, force no winner. Never combine dollars, minutes and coverage into an overall score; deterministic explanations are sufficient.
