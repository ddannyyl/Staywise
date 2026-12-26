"""Apply explicit review choices to one immutable input's typed facts."""

import re
from datetime import datetime

from pydantic import TypeAdapter, ValidationError

from app.domain.validation import validate_input_hash
from app.schemas.common import Concept
from app.schemas.listing import ListingFacts, ListingInput, PetPolicy, Quote
from app.schemas.review import ReviewEdit, ReviewRequest
from app.services.extraction_facts import normalize_amenity
from app.services.shortlist import ServiceError

CONCEPT_ID = TypeAdapter(Concept)
NESTED_FIELDS = {"quote": Quote.model_fields, "pets": PetPolicy.model_fields}
COLLECTION_FIELDS = {"amenities", "sleeping_arrangements"}


def invalid_edit(path: str, message: str) -> ServiceError:
    return ServiceError(422, "INVALID_REVIEW_FACT", message, fields=(path,))


def fact_path(path: str) -> tuple[str, ...]:
    section, separator, name = path.partition(".")
    if not separator:
        if section in ListingFacts.model_fields and section not in NESTED_FIELDS.keys() | COLLECTION_FIELDS:
            return (section,)
    elif section in NESTED_FIELDS and name in NESTED_FIELDS[section]:
        return section, name
    elif section == "amenities":
        try:
            CONCEPT_ID.validate_python(name)
        except ValidationError:
            pass
        else:
            return section, name
    elif section == "sleeping_arrangements" and re.fullmatch(r"0|[1-9][0-9]{0,2}", name) and int(name) < 500:
        return section, name
    raise invalid_edit(path, "Use a recognized listing fact path.")


def read_fact(facts: dict, path: tuple[str, ...]) -> dict | None:
    section, *fields = path
    if not fields:
        return facts.get(section)
    name = fields[0]
    if section == "sleeping_arrangements":
        arrangements = facts.get(section, [])
        index = int(name)
        return arrangements[index] if index < len(arrangements) else None
    return facts.get(section, {}).get(name)


def write_fact(facts: dict, path: tuple[str, ...], fact: dict) -> None:
    section, *fields = path
    if not fields:
        facts[section] = fact
    elif section == "sleeping_arrangements":
        arrangements = facts.setdefault(section, [])
        index = int(fields[0])
        arrangements.extend({} for _ in range(index + 1 - len(arrangements)))
        arrangements[index] = fact
    else:
        facts.setdefault(section, {})[fields[0]] = fact


def confirmed_fact(facts: dict, path: str, parts: tuple[str, ...], source: ListingInput) -> dict:
    candidate = read_fact(facts, parts)
    if candidate is None:
        raise ServiceError(
            422, "REVIEW_FACT_UNAVAILABLE", "This fact is absent from the selected input or draft.",
            fields=(path,),
        )
    excerpt = candidate.get("evidence_text")
    if (
        candidate.get("source") != source.source
        or candidate.get("input_id") != str(source.input_id)
        or not excerpt or excerpt not in source.text
        or (source.source == "apify_import" and not candidate.get("json_pointer"))
    ):
        raise ServiceError(
            422, "REVIEW_EVIDENCE_INVALID", "The proposed evidence does not match the saved input.",
            fields=(path,),
        )
    return {**candidate, "confirmed_by_user": True, "support_validated": False}


def edited_fact(
    edit: ReviewEdit, path: str, parts: tuple[str, ...], previous: dict | None, provenance: dict,
) -> dict:
    observation = edit.model_dump(mode="json", exclude_none=True)
    if parts[0] == "amenities":
        if "value" in observation:
            raise invalid_edit(path, "Set an amenity's state without a scalar value.")
        if edit.source_wording is not None and normalize_amenity(edit.source_wording) != parts[1]:
            raise invalid_edit(path, "Amenity wording must normalize to the concept in its path.")
        if "source_wording" not in observation and (previous or {}).get("source_wording"):
            observation["source_wording"] = previous["source_wording"]
    elif "source_wording" in observation:
        raise invalid_edit(path, "Source wording only applies to amenities.")
    # Pydantic's date type also accepts Unix timestamps. Review uses the same
    # calendar-date representation as captured quote context.
    if path in {"quote.check_in", "quote.check_out"} and edit.value is not None and (
        not isinstance(edit.value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", edit.value) is None
    ):
        raise invalid_edit(path, "Quote dates must use YYYY-MM-DD.")
    return observation | provenance


def apply_review(
    request: ReviewRequest, source: ListingInput, *, current_facts: dict,
    candidates: ListingFacts | None, prior_revision: int, reviewed_at: datetime,
) -> dict:
    try:
        validate_input_hash(source)
    except ValueError:
        raise ServiceError(409, "REVIEW_INPUT_INVALID", "The saved source representation could not be verified.") from None
    # Rebuild the mutable working copy from typed facts. The stored JSON is
    # never mutated in place, including when a later validation fails.
    facts = ListingFacts.model_validate(current_facts).model_dump(mode="json", exclude_defaults=True)
    candidates_json = candidates.model_dump(mode="json", exclude_defaults=True) if candidates is not None else {}
    for path in request.confirm_paths:
        parts = fact_path(path)
        write_fact(facts, parts, confirmed_fact(candidates_json, path, parts, source))

    provenance = {
        "source": "user_edit",
        "input_id": str(source.input_id),
        "confirmed_by_user": True,
        "edited_at": reviewed_at.isoformat(),
        "prior_snapshot_revision": prior_revision,
    }
    for path, edit in request.edits.items():
        parts = fact_path(path)
        if edit.evidence_text is not None and edit.evidence_text not in source.text:
            raise ServiceError(
                422, "REVIEW_EVIDENCE_INVALID", "Evidence must occur literally in the saved input.",
                fields=(path,),
            )
        previous = read_fact(facts, parts)
        write_fact(facts, parts, edited_fact(edit, path, parts, previous, provenance))

    try:
        return ListingFacts.model_validate(facts).model_dump(mode="json", exclude_defaults=True)
    except ValidationError as error:
        issue = error.errors(include_url=False, include_context=False, include_input=False)[0]
        path = ".".join(map(str, issue["loc"])) or "edits"
        raise invalid_edit(path, issue["msg"].removeprefix("Value error, ")) from None
