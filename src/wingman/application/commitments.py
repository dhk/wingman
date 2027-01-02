"""Who owes whom what, across every relationship (#435).

Built only from what the user tagged, never inferred (owner's choice,
2026-12-31: tagging now, a model later):

- a relationship log entry logged with owes='me' or owes='them' is one
  commitment, its note the item;
- a saved objective's next move is the user's own next step, so it is
  always waiting on them ("waiting on me").

Marking one done takes it off the list for good. A next move's key
includes its text, so rewriting the next move brings the new one back.
Deterministic, local data, no model call.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime

from wingman.application.ingest import IngestError
from wingman.domain.relationship import Owes, RelationshipObjective
from wingman.infrastructure.storage import Storage

# A "waiting on me" item this old earns a digest nudge, the same way an
# objective gone quiet earns a review (RFC-037 pt 4).
STALE_AFTER_DAYS = 14


@dataclass(frozen=True)
class Commitment:
    key: str
    person: str
    owes: Owes
    text: str
    since: datetime
    from_next_move: bool

    @property
    def short_id(self) -> str:
        return hashlib.sha256(self.key.encode("utf-8")).hexdigest()[:8]

    def age_days(self, now: datetime) -> int:
        return (now - self.since).days


def _next_move_key(objective_id: str, next_move: str) -> str:
    digest = hashlib.sha256(next_move.strip().encode("utf-8")).hexdigest()[:12]
    return f"next-move:{objective_id}:{digest}"


def next_move_done(objective: RelationshipObjective, storage: Storage) -> bool:
    """True once the user marked this exact next move done.

    Keyed on the wording, so rewriting the next move opens it again.
    """
    key = _next_move_key(objective.objective_id, objective.next_move)
    return key in storage.done_commitment_keys()


def open_commitments(storage: Storage) -> list[Commitment]:
    """Every open commitment, oldest first."""
    done = storage.done_commitment_keys()
    names = {person.person_id: person.name for person in storage.list_people()}
    items: list[Commitment] = []
    for entry in storage.list_log_entries():
        if entry.owes is None or entry.entry_id in done:
            continue
        items.append(
            Commitment(
                key=entry.entry_id,
                person=names.get(entry.person_id, "(someone no longer listed)"),
                owes=entry.owes,
                text=entry.note.strip(),
                since=entry.happened_at,
                from_next_move=False,
            )
        )
    for objective in storage.list_objectives():
        if not objective.next_move.strip():
            continue
        key = _next_move_key(objective.objective_id, objective.next_move)
        if key in done or objective.person_id not in names:
            continue
        items.append(
            Commitment(
                key=key,
                person=names[objective.person_id],
                owes=Owes.ME,
                text=objective.next_move.strip(),
                since=objective.updated_at,
                from_next_move=True,
            )
        )
    return sorted(items, key=lambda item: item.since)


def mark_done(ref: str, storage: Storage, now: datetime | None = None) -> Commitment:
    """Mark one commitment done by the 8-character id the list prints."""
    wanted = ref.strip().lower()
    if not wanted:
        raise IngestError("no commitment given; the list prints an 8-character id for each.")
    matches = [item for item in open_commitments(storage) if item.short_id.startswith(wanted)]
    if not matches:
        raise IngestError(f"no open commitment with id {ref!r}; nothing was changed.")
    if len(matches) > 1:
        raise IngestError(f"{ref!r} matches {len(matches)} commitments; use more characters.")
    storage.mark_commitment_done(matches[0].key, now or datetime.now(UTC))
    return matches[0]


def render_commitments(items: list[Commitment], now: datetime | None = None) -> str:
    if not items:
        return (
            "Nothing outstanding. Tag a log entry with owes='me' or owes='them' to track "
            "who owes the next step; a saved objective's next move is listed as yours."
        )
    now = now or datetime.now(UTC)
    lines: list[str] = []
    for owes, heading in ((Owes.ME, "Waiting on me"), (Owes.THEM, "Waiting on them")):
        group = [item for item in items if item.owes is owes]
        if not group:
            continue
        lines.append(f"{heading} ({len(group)}):")
        for item in group:
            origin = " (next move)" if item.from_next_move else ""
            lines.append(
                f"- {item.person}: {item.text}{origin}  {item.age_days(now)}d  ({item.short_id})"
            )
        lines.append("")
    lines.append("Mark one done with its id.")
    return "\n".join(lines)
