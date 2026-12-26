"""Translate Gemini's restricted output into evidence-linked, unreviewed facts."""

import json
import re
import unicodedata
from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictInt, ValidationError, model_validator

from app.domain.validation import validate_evidence, validate_input_hash
from app.schemas.common import Schema
from app.schemas.listing import ExtractionDraft, ListingFacts, ListingInput, Provenance
from app.services.gemini import PROMPT_VERSION, ExtractionProblem, GeminiProposal, strict_json

Text = Annotated[str, Field(max_length=2000)]
Excerpt = Annotated[str, Field(min_length=1, max_length=2000)]
ScalarField = Literal[
    "title", "max_humans", "bedrooms", "beds", "sleeping_arrangement",
    "quote.check_in", "quote.check_out", "quote.guests", "quote.pets", "quote.total",
    "quote.nightly_rate", "quote.currency", "quote.fee_completeness", "quote.pet_fee_applicability",
    "pets.allowed", "pets.max_count", "pets.restrictions", "pets.fee", "pets.fee_currency",
    "amenity_completeness", "cancellation", "location_label", "coordinates",
]


class Candidate(Schema):
    evidence_text: Excerpt
    conditions: Text | None

    @model_validator(mode="after")
    def validate_excerpt(self) -> "Candidate":
        if not self.evidence_text.strip():
            raise ValueError("evidence cannot be blank")
        return self


class CandidateCoordinates(Schema):
    latitude: Annotated[str, Field(max_length=40)]
    longitude: Annotated[str, Field(max_length=40)]
    precision: Literal["exact", "approximate", "unknown"]


class ScalarCandidate(Candidate):
    field: ScalarField
    state: Literal["known", "unknown", "conditional", "conflicting"]
    value: Text | StrictInt | StrictBool | CandidateCoordinates | None


class AmenityCandidate(Candidate):
    state: Literal["present", "absent", "unknown", "conditional", "conflicting"]
    source_wording: Excerpt


class GeminiOutput(Schema):
    facts: list[ScalarCandidate] = Field(max_length=525)
    amenities: list[AmenityCandidate] = Field(max_length=500)


def gemini_schema() -> dict:
    schema = GeminiOutput.model_json_schema()
    definitions = schema.pop("$defs")

    def simplify(node):
        if isinstance(node, list):
            return [simplify(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return simplify(definitions[node["$ref"].split("/")[-1]])
        # Large collection bounds expand the provider's decoding grammar.
        # Length and count bounds are still enforced by the local output DTO.
        return {
            key: simplify(value) for key, value in node.items()
            if key not in {"maxItems", "minLength", "maxLength"}
        }

    return simplify(schema)


OUTPUT_SCHEMA = gemini_schema()


def evidence_for(candidate: Candidate, source: ListingInput) -> dict:
    evidence = Provenance(input_id=source.input_id, source=source.source, evidence_text=candidate.evidence_text)
    try:
        validate_evidence(evidence, source)
    except ValueError:
        raise ExtractionProblem("GEMINI_EVIDENCE_INVALID") from None
    return evidence.model_dump(exclude_defaults=True)


def normalize_amenity(phrase: str) -> str:
    label = unicodedata.normalize("NFKC", phrase).strip().casefold()
    concept = "-".join(re.findall(r"[^\W_]+", label))
    return "wifi" if concept == "wi-fi" else concept


def normalize_output(output: GeminiProposal, source: ListingInput) -> ExtractionDraft:
    raw = strict_json(output.text)
    try:
        # JSON can encode isolated surrogate code points through escapes.
        json.dumps(raw, ensure_ascii=False, allow_nan=False).encode("utf-8")
        proposed = GeminiOutput.model_validate(raw)
        validate_input_hash(source)
        facts = build_facts(proposed, source)
    except (ValidationError, ValueError, RecursionError):
        raise ExtractionProblem("GEMINI_OUTPUT_INVALID") from None
    return ExtractionDraft(
        input_id=source.input_id, input_revision=source.revision,
        model_version=output.model_version, prompt_version=PROMPT_VERSION, facts=facts,
    )


def build_facts(proposed: GeminiOutput, source: ListingInput) -> ListingFacts:
    facts: dict = {"quote": {}, "pets": {}, "sleeping_arrangements": [], "amenities": {}}
    for candidate in proposed.facts:
        if candidate.state != "conditional" and candidate.conditions is not None:
            raise ValueError("only conditional facts can have conditions")
        value = candidate.value
        if candidate.field in ("quote.check_in", "quote.check_out") and value is not None:
            if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
                raise ValueError("quote dates must use YYYY-MM-DD")
        if candidate.field in ("quote.total", "quote.nightly_rate", "pets.fee") and value is not None:
            if not isinstance(value, str) or re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value) is None:
                raise ValueError("money needs a plain decimal string")
        record = {
            **evidence_for(candidate, source), "state": candidate.state, "conditions": candidate.conditions,
            "value": value.model_dump() if isinstance(value, CandidateCoordinates) else value,
        }
        field = candidate.field
        if field == "sleeping_arrangement":
            facts["sleeping_arrangements"].append(record)
            continue
        section, separator, key = field.partition(".")
        target = facts[section] if separator else facts
        name = key if separator else section
        if name in target:
            raise ValueError("a scalar fact can only appear once")
        target[name] = record

    for candidate in proposed.amenities:
        if candidate.state != "conditional" and candidate.conditions is not None:
            raise ValueError("only conditional amenities can have conditions")
        if candidate.source_wording not in candidate.evidence_text:
            raise ExtractionProblem("GEMINI_EVIDENCE_INVALID")
        concept = normalize_amenity(candidate.source_wording)
        if concept in facts["amenities"]:
            raise ValueError("an amenity concept can only appear once")
        facts["amenities"][concept] = {
            **evidence_for(candidate, source), **candidate.model_dump(),
        }

    # This second validation checks per-field types, scalar/amenity states,
    # coordinate ranges, quote dates, and money/currency consistency.
    return ListingFacts.model_validate(facts)
