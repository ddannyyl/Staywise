# Technical design

## Boundaries

Stack: Python/FastAPI/Pydantic, SQLAlchemy/SQLite, React/Vite/TypeScript/Tailwind and Pytest. Structured extraction uses a server-side provider adapter; HeiGIT/openrouteservice is selected for geocoding/driving.

```text
Requirements + independent URL entries -> SQLite
Per-entry text -> LLM draft -> validation -> user review -> saved snapshot
Preference text -> proposals -> user confirmation
Confirmed destination + usable coordinates -> driving estimate
Saved inputs -> deterministic comparison -> reasons, trade-offs, unknowns
```

Separate API DTOs, domain objects and ORM models. Keep extraction, validation/rules and persistence independent. See [contracts](data-contracts.md), [rules](decision-engine.md) and [open decisions](decisions.md).

## Ingestion and review

1. Validate 2–5 Airbnb room URLs, normalize benign variations and deduplicate. Save original links and independent entry states. URL storage never means contents were fetched.
2. Use only authorized import adapters. The proposed baseline importer returns `manual_input_required`; fixtures support offline demos. Never use arbitrary submitted URLs, private endpoints, bypasses or session workarounds.
3. Bound pasted input, preserve its evidence representation, and record source/hash/time. Treat embedded instructions as untrusted data.
4. An injectable extractor proposes structured facts, unknowns and snippets. Validate schema, cross-field consistency and snippet occurrence; text matches alone do not establish semantic support.
5. Keep extraction errors per entry. Preserve saved text, allow bounded retry/manual correction, and distinguish text saved from extraction failed.
6. Review quote context, sleeping, pets, amenities, cancellation and location. Save edits with `user_edit` provenance and a reviewed snapshot; recompute without calling the extractor.

## Persistence and providers

Proposed: SQLite JSON for nested sparse facts, with separate input/draft/snapshot records. Recompute comparisons rather than requiring stored results. Track input versions; requirement, snapshot, preference or route edits invalidate affected results. Revision format, retention and cache policy need resolution before reliance on them.

Small importer, extractor, geocoder and route-provider interfaces support offline fakes. Synchronous extraction is a proposed simple starting point. httpx is a candidate client; add only dependencies needed by the slice.

Confirm the destination before routing. Use legitimately sourced/user-confirmed listing coordinates, preserving exact/approximate/unknown precision. Retain provider, request time, destination and normalized km/minutes; cache repeated coordinate pairs. Missing keys, quota or outages leave other dimensions usable.

Before live integration, verify provider authentication, endpoints and quotas in the [HeiGIT playground](https://playground.heigit.org/). Check [Airbnb platform terms](https://www.airbnb.com/help/article/2908) and [API terms](https://www.airbnb.com/help/article/3418) before considering authorized enrichment; no access is assumed.

## Input and credential handling

Keep keys server-side in environment variables and out of logs. Escape displayed input, bound payloads/list counts, use a local CORS allowlist and stable actionable errors. Allowlist authorized adapter destinations to prevent SSRF. Log request/listing IDs, provider latency and failures without secrets. Preserve necessary input/evidence while avoiding indefinite retention or redistribution of full third-party pages.

## Local setup

Prerequisites: Python 3.11+, Node.js/npm and PowerShell. See [README](../README.md#current-status) for implementation status and tooling gaps.

From the repository root:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
npm.cmd --prefix frontend ci
```

Run in separate terminals:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --app-dir backend
```

```powershell
npm.cmd --prefix frontend run dev
```

Health: `/api/health`; API schema: `/docs`. For verification use [evaluation checks](evaluation.md#checks).
