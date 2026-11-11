# Evaluation

[Product acceptance](product.md#acceptance-checklist) defines completion; [rules](decision-engine.md) define expected decisions. Run deterministic tests offline; keep live extraction evaluation opt-in.

## Cases

| Case | Expected behavior |
|---|---|
| No pets / explicit prohibition / count limit exceeded | Skip policy / fail / fail |
| Positive pets with unknown acceptance or fee applicability | Needs verification unless another confirmed failure |
| Insufficient capacity or beds despite high occupancy | Fail the relevant requirement; humans/pets stay separate |
| Required amenity absent / unmentioned / unresolved conditional | Fail / unknown / unknown |
| Wrong quote dates, humans or currency | Not price-comparable; no budget pass |
| Matching verified total above budget | Ineligible |
| Nightly-only/missing total or incomplete fees | Needs verification; never invent a total |
| Trusted route exceeds required / preferred limit | Fail / trade-off only |
| Missing/approximate near-threshold route or outage | No false pass; other dimensions remain usable |
| Same facts in different URL order | Same per-entry decisions/coverage |
| No preferences | null/not_applicable |
| Present BBQ + unknown hot tub | 75–100% under proposed 3/1 weights, once approved |
| One import/extraction fails | Other entries remain saved; retry/manual recovery works |
| Correction or requirement edit | Invalidate/recompute without extraction |
| Contradiction, injection or invented evidence | Preserve uncertainty, execute no embedded instructions, reject unsupported grounding |
| No eligible candidates | No forced winner |

Add malformed DTO/API tests, persistence/reload and stale-review checks. Test cancellation boundaries/timezones after policy approval.

## Fixtures and acceptance path

Use 5–10 synthetic or permission-appropriate fixtures with raw text, expected typed facts/evidence and decisions for a fixed trip. Cover synonyms/uncommon features, missing prices/currency, quote mismatches, sleeping, pets/fees, cancellation and location uncertainty. Missing labels remain unknown; preserve permitted origins and avoid publishing private/full third-party content.

An illustrative trip is Waterloo, CAD 600 total, four humans, one pet, two bedrooms, three beds, Wi-Fi/parking and a required 20-minute drive. Fixture dates must be explicit and match the quote. These are synthetic inputs, never user defaults.

Demonstrate three URLs -> per-entry paste -> extraction -> review/correct -> reload -> compare -> edit requirements -> recompute, plus failed-extraction recovery. Distinguish fake providers from actual LLM runs and mocked routes from live estimates.

## Measurement

Record fixture/model/prompt versions and evaluation date. Report per-field exact match or precision/recall, quote-context and fact-state accuracy, invalid schema rate, unsupported assertions/all assertions, decision/reason accuracy and repeatability. Literal snippet checks alone do not prove semantic support.

Save machine-readable outputs, failures and numerators/denominators. Latency/tokens/cost are optional measured additions with methodology. Document benchmark commands/results only after implementation; never infer accuracy from schema validity or mocked runs.

## Checks

From the repository root, with pytest installed in the local environment:

```powershell
Push-Location backend
..\.venv\Scripts\python.exe -m pytest tests/test_constraints.py
Pop-Location
```

Frontend scripts:

```powershell
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run lint
```

The constraint command targets that test file; expand verification as behavior is implemented. Keep runnable commands and actual results accurate, and use [README](../README.md#current-status) for implementation/tooling status.
