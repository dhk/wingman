"""Where a person's call transcripts come from (RFC-094).

A source is configuration only. It never holds a credential: the connectors are
authenticated in the client, which fetches and hands text to Wingman.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator, model_validator


class TranscriptSourceKind(StrEnum):
    WISPR_FLOW = "wispr_flow"
    GEMINI_DRIVE = "gemini_drive"
    FILE_DROP = "file_drop"


#: The only locator keys each kind accepts. An allow-list, so a token or a
#: server path cannot be stored under a key nothing reads.
LOCATOR_KEYS: dict[TranscriptSourceKind, frozenset[str]] = {
    TranscriptSourceKind.WISPR_FLOW: frozenset({"folder"}),
    TranscriptSourceKind.GEMINI_DRIVE: frozenset({"drive_query"}),
    TranscriptSourceKind.FILE_DROP: frozenset(),
}


class TranscriptSource(BaseModel):
    # The id also names the drop folder, so it is never a path.
    source_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    kind: TranscriptSourceKind
    enabled: bool = True
    lookback_days: int = Field(default=14, ge=1, le=365)
    locator: dict[str, str] = Field(default_factory=dict)
    #: Last-seen modified time; a sweep sets it. None until the first one.
    cursor: datetime | None = None

    @field_validator("locator")
    @classmethod
    def _strip_empty(cls, value: dict[str, str]) -> dict[str, str]:
        return {key: text.strip() for key, text in value.items() if text.strip()}

    @model_validator(mode="after")
    def _known_locator_keys(self) -> TranscriptSource:
        unknown = sorted(set(self.locator) - LOCATOR_KEYS[self.kind])
        if unknown:
            allowed = ", ".join(sorted(LOCATOR_KEYS[self.kind])) or "none"
            raise ValueError(
                f"{self.kind.value} does not take {', '.join(unknown)} (allowed: {allowed})"
            )
        return self
