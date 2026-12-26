"""Local evidence and preference checks; these do not establish semantic truth."""

from hashlib import sha256

from app.schemas.common import Concept
from app.schemas.listing import ListingInput, ListingSnapshot, Provenance
from app.schemas.shortlist import AmenitySelection


def validate_input_hash(record: ListingInput) -> None:
    if sha256(record.text.encode("utf-8")).hexdigest() != record.sha256:
        raise ValueError("input SHA-256 does not match the original representation")


def validate_evidence(provenance: Provenance, record: ListingInput) -> None:
    """Literal grounding only. Never sets support_validated or confirms a fact."""
    validate_input_hash(record)
    if provenance.input_id != record.input_id or provenance.source != record.source:
        raise ValueError("evidence must reference its original input and source")
    if provenance.evidence_text is None or provenance.evidence_text not in record.text:
        raise ValueError("evidence excerpt must occur literally in the input")


def amenity_union(listings: list[ListingSnapshot]) -> list[Concept]:
    """Reviewed, supported mentioned concepts; preserve absence and uncommon IDs."""
    return sorted({
        concept for listing in listings if listing.current_review
        for concept, observation in listing.amenities.items()
        if observation.state in {"present", "absent", "conditional"} and observation.supported
        and (observation.input_id is None or observation.input_id == listing.input_id)
    })


def validate_selection(selection: AmenitySelection, union: list[str], *, current_union_revision: int) -> None:
    if selection.union_revision != current_union_revision:
        raise ValueError("STALE_UNION: reload before confirming preferences")
    if len(set(selection.valued_amenities)) != len(selection.valued_amenities):
        raise ValueError("selected concepts must be unique")
    if set(selection.valued_amenities) - set(union):
        raise ValueError("selected concepts must come from the extracted shortlist union")


def missing_selected_amenities(selected: list[str], refreshed_union: list[str]) -> list[str]:
    """Return confirmation candidates; never silently remove a saved selection."""
    return sorted(set(selected) - set(refreshed_union))
