"""URL validation is purely syntactic and never resolves or fetches a URL."""

import re
from urllib.parse import urlsplit

from pydantic import Field, model_validator

from app.schemas.common import Concept, Count, Schema

HOSTS = {"airbnb.com", "www.airbnb.com", "airbnb.ca", "www.airbnb.ca"}


class ListingURL(Schema):
    original_url: str = Field(min_length=1, max_length=2048)

    @model_validator(mode="after")
    def validate_url(self) -> "ListingURL":
        value = self.original_url
        if any(char.isspace() or ord(char) < 32 for char in value) or "\\" in value:
            raise ValueError("URL cannot contain whitespace, control characters or backslashes")
        parsed = urlsplit(value)
        if parsed.scheme != "https" or parsed.hostname not in HOSTS:
            raise ValueError("use an HTTPS Airbnb .com or .ca room URL")
        if parsed.username is not None or parsed.password is not None or ":" in parsed.netloc:
            raise ValueError("credentials and ports are not allowed")
        if re.fullmatch(r"/rooms/[0-9]+/?", parsed.path) is None:
            raise ValueError("URL must identify one numeric Airbnb room")
        if int(parsed.path.split("/")[2]) == 0:
            raise ValueError("room ID must be positive")
        return self

    @property
    def room_id(self) -> str:
        return str(int(urlsplit(self.original_url).path.split("/")[2]))

    @property
    def canonical_url(self) -> str:
        return f"https://www.airbnb.com/rooms/{self.room_id}"


class ShortlistReplace(Schema):
    expected_revision: Count
    urls: list[str] = Field(min_length=2, max_length=10)

    @model_validator(mode="after")
    def validate_entries(self) -> "ShortlistReplace":
        seen: dict[str, int] = {}
        for index, value in enumerate(self.urls):
            room_id = ListingURL(original_url=value).room_id
            if room_id in seen:
                raise ValueError(f"duplicate room at conflicting indexes {seen[room_id]} and {index}")
            seen[room_id] = index
        return self


class AmenitySelection(Schema):
    expected_revision: Count
    union_revision: Count
    valued_amenities: list[Concept] = Field(max_length=5000)
