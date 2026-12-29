"""What changed since a moment: a cheap cursor for a dashboard (#504).

A caller that renders the workspace (opportunities, people, corpus, the
digest, job criteria) re-reads everything to refresh today. This returns
only the ids that moved since a timestamp, plus whether the digest or the
criteria changed, and an ``as_of`` to pass back next time. No payloads:
the caller re-reads just what moved.

Where the facts come from:

- opportunities, people, corpus: ``change_marks``, stamped by the storage
  method that writes the record, in the same transaction. A
  re-assessment, a stage change or a newly composed pack marks the
  opportunity; adding, updating, merging or deleting a person marks that
  person (a deleted id simply no longer reads back). Only the record
  itself counts: news or a dossier about a person does not mark the
  person.
- digest: true when an overnight run wrote a newer digest file, or a
  triage verdict (mute, snooze, done, undo) changed, since either changes
  what the digest read shows.
- criteria: true when the job-criteria file was written.

Changes made before this existed were never marked, so a timestamp from
before the upgrade reports only what changed after it.

The cursor overlaps by a few seconds (``CURSOR_OVERLAP``). A mark is
stamped just before its write commits, so a poll that lands in that gap
cannot see it yet but returns an ``as_of`` after its stamp; without the
overlap the next poll would skip it for good. Every storage method marks
immediately before its commit, so the gap is the commit itself, and
the overlap only means an id can appear in two consecutive polls, which
costs the caller one extra re-read.

Reading the changes prunes expired snoozes, exactly as reading the digest
does, so a snooze that ran out since the last poll flags the digest.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, Field

from wingman.application.ingest import IngestError
from wingman.infrastructure.config import Config
from wingman.infrastructure.storage import Storage

CURSOR_OVERLAP = timedelta(seconds=5)


class ChangeSet(BaseModel):
    since: datetime
    as_of: datetime
    opportunities: list[str] = Field(default_factory=list)
    people: list[str] = Field(default_factory=list)
    corpus: list[str] = Field(default_factory=list)
    digest: bool = False
    criteria: bool = False


def parse_since(text: str) -> datetime:
    """An ISO-8601 timestamp with a timezone; a bare one is refused, not guessed."""
    raw = text.strip()
    if not raw:
        raise IngestError(
            "since is required: an ISO-8601 timestamp, e.g. the as_of a previous call returned."
        )
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise IngestError(f"since {raw!r} is not an ISO-8601 timestamp.") from exc
    if moment.tzinfo is None:
        raise IngestError(
            f"since {raw!r} has no timezone; add one (e.g. 'Z' for UTC) so it is not guessed."
        )
    return moment


def _written_since(path: Path | None, since: datetime) -> bool:
    if path is None:
        return False
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=UTC) >= since
    except FileNotFoundError:
        return False


def changes_since(since: datetime, config: Config, storage: Storage) -> ChangeSet:
    from wingman.application.focus import latest_digest
    from wingman.application.job_scoring import criteria_path
    from wingman.application.triage import active_suppressions

    as_of = datetime.now(UTC)
    # An expired snooze changes what the digest shows without anyone
    # writing; pruning it here marks the verdict, as a digest read would.
    active_suppressions(storage)
    window = since - CURSOR_OVERLAP
    marks = storage.changed_since(window)
    return ChangeSet(
        since=since,
        as_of=as_of,
        opportunities=marks.get("opportunity", []),
        people=marks.get("person", []),
        corpus=marks.get("corpus", []),
        digest=bool(marks.get("verdict")) or _written_since(latest_digest(config), window),
        criteria=_written_since(criteria_path(config), window),
    )


def render_changes(changes: ChangeSet) -> str:
    """The change set as JSON: the caller is a program, not a reader."""
    return changes.model_dump_json(indent=2)
