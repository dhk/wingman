"""Take in one recorded meeting: parse it, keep the original for 90 days (RFC-094).

Deterministic, and independent of how the text arrived. Nothing is extracted
and nothing is filed against a person.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from wingman.application.ingest import IngestError
from wingman.application.transcript import Turn
from wingman.domain.transcript_source import TranscriptSourceKind
from wingman.infrastructure.config import Config
from wingman.infrastructure.storage import Storage

RETENTION = timedelta(days=90)
#: A recording that ended more recently than this may still be being written.
_SETTLE = timedelta(minutes=30)
_DUPLICATE_WINDOW = timedelta(minutes=10)
_SPEAKER = re.compile(r"^([^:\n]{1,80}):[ \t]+(.*)$")
_TRUNCATED = re.compile(r"\(\.\.\.truncated, \d+ chars remaining")
ORIGINALS_DIR = "transcript-originals"


class Meeting(BaseModel):
    """What a source hands over about one recording."""

    model_config = ConfigDict(extra="forbid")

    external_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    started_at: AwareDatetime
    ended_at: AwareDatetime
    title: str = ""
    attendees: list[str] = Field(default_factory=list)
    link: str = ""
    transcript: str = ""
    #: Health-related: keep the link and date, nothing else.
    link_only: bool = False


def parse_wispr(text: str) -> list[Turn]:
    """'Name: words' lines. Wispr gives no per-turn timestamps."""
    if _TRUNCATED.search(text):
        raise IngestError("The transcript is truncated; fetch the rest first. Nothing was stored.")
    turns: list[Turn] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or (line.startswith("<<<") and line.endswith(">>>")):
            continue
        match = _SPEAKER.match(line)
        if match:
            turns.append(Turn("", match.group(1).strip(), match.group(2).strip()))
        elif turns:
            last = turns[-1]
            turns[-1] = Turn("", last.speaker, f"{last.text} {line}")
    return turns


def _original_path(config: Config, source_id: str, content_hash: str) -> str:
    return f"{ORIGINALS_DIR}/{source_id}/{content_hash}.json"


def purge_expired(config: Config, storage: Storage, now: datetime) -> int:
    """Delete originals fetched more than 90 days ago; keep their record.

    Files are also swept by their own age: a forced restore of an older backup
    leaves originals behind that the database no longer knows about.
    """
    cutoff = (now - RETENTION).timestamp()
    for path in (config.inbox_dir / ORIGINALS_DIR).glob("*/*.json"):
        if path.stat().st_mtime < cutoff:
            path.unlink(missing_ok=True)
    expired = storage.transcript_originals_fetched_before(now - RETENTION)
    for source_id, external_id, content_hash in expired:
        (config.inbox_dir / _original_path(config, source_id, content_hash)).unlink(missing_ok=True)
        storage.expire_transcript_original(source_id, external_id, content_hash)
    return len(expired)


def _delete_originals(config: Config, source_id: str, external_id: str) -> None:
    """Every stored version of one recording, whether or not the database lists it.

    A file that cannot be read cannot be ruled out, so it goes too.
    """
    for path in (config.inbox_dir / ORIGINALS_DIR / source_id).glob("*.json"):
        try:
            stored = json.loads(path.read_bytes())["external_id"]
        except (ValueError, KeyError, TypeError):
            stored = external_id
        if stored == external_id:
            path.unlink(missing_ok=True)


def _names(attendees: list[str]) -> set[str]:
    return {" ".join(name.split()).casefold() for name in attendees if name.strip()}


def _probable_duplicates(source_id: str, meeting: Meeting, storage: Storage) -> list[str]:
    """Same start (near enough) and a shared attendee. Flagged, never merged."""
    found = []
    for other_source, other_id, started, attendees in storage.transcript_original_times():
        if (other_source, other_id) == (source_id, meeting.external_id):
            continue
        if abs(started - meeting.started_at) <= _DUPLICATE_WINDOW and _names(attendees) & _names(
            meeting.attendees
        ):
            found.append(f"{other_source}/{other_id}")
    return sorted(set(found))


def intake(source_id: str, data: object, storage: Storage, config: Config, *, now: datetime) -> str:
    purge_expired(config, storage, now)
    source = storage.get_transcript_source(source_id)
    if source is None:
        raise IngestError(f"No transcript source {source_id!r}. Nothing was stored.")
    if not source.enabled:
        raise IngestError(f"Source {source_id!r} is disabled. Nothing was stored.")
    if source.kind is not TranscriptSourceKind.WISPR_FLOW:
        raise IngestError("Only wispr_flow recordings can be taken in so far. Nothing was stored.")
    try:
        meeting = Meeting.model_validate(data)
    except ValidationError as exc:
        # Field names only: the values are other people's words.
        fields = ", ".join(sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()}))
        raise IngestError(f"Invalid meeting ({fields}). Nothing was stored.") from None
    name = f"{source_id}/{meeting.external_id}"
    if meeting.ended_at > now - _SETTLE:
        return f"Deferred {name}: it ended less than 30 minutes ago. Nothing was stored."

    if meeting.link_only:
        record = {"link": meeting.link, "date": meeting.started_at.date().isoformat()}
        content_hash = hashlib.sha256(json.dumps(record).encode()).hexdigest()
        # Files first: if a delete fails, the database still tracks them.
        _delete_originals(config, source_id, meeting.external_id)
        storage.keep_transcript_link_only(
            source_id, meeting.external_id, meeting.link, record["date"]
        )
        storage.record_transcript(source_id, meeting.external_id, content_hash, now, "link_only")
        return f"Kept the link only for {name}. No title or content was stored."

    turns = parse_wispr(meeting.transcript)
    if not turns:
        return f"Deferred {name}: no transcript turns yet. Nothing was stored."
    original = meeting.model_dump_json(exclude={"link_only"}).encode()
    content_hash = hashlib.sha256(original).hexdigest()
    known = storage.transcript_ledger_hash(source_id, meeting.external_id)
    path = config.inbox_dir / _original_path(config, source_id, content_hash)
    # The ledger outlives the file (expiry, or a restore from backup).
    if known == content_hash and path.exists():
        return f"Already stored {name}; nothing changed."
    duplicates = _probable_duplicates(source_id, meeting, storage)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600)
    path.write_bytes(original)
    storage.record_transcript(
        source_id,
        meeting.external_id,
        content_hash,
        now,
        "stored",
        link=meeting.link,
        started_at=meeting.started_at,
        attendees=meeting.attendees,
    )
    speakers = len({turn.speaker for turn in turns})
    changed = " (changed upstream)" if known and known != content_hash else ""
    lines = [
        f"Stored {name}{changed}: {len(turns)} turns, {speakers} speakers.",
        "The original is deleted after 90 days.",
    ]
    if duplicates:
        lines.append(f"Probably the same call as {', '.join(duplicates)}; both were kept.")
    lines.append("Nothing was extracted or filed.")
    return "\n".join(lines)
