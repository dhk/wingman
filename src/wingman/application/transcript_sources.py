"""Configure transcript sources and dry-run them (RFC-094, slice 1).

Nothing here fetches, stores or files a transcript.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import ValidationError

from wingman.application.ingest import IngestError
from wingman.domain.transcript_source import TranscriptSource, TranscriptSourceKind
from wingman.infrastructure.config import Config
from wingman.infrastructure.storage import Storage

_SUFFIXES = {".md", ".txt", ".pdf"}
_MAX_BYTES = 10 * 1024 * 1024


def drop_dir(config: Config, source_id: str) -> Path:
    """The one directory a file_drop source may read. Not configurable: a
    hosted tenant must never be able to point a source at a server path."""
    return config.inbox_dir / "transcript-drop" / source_id


def _build(**fields: object) -> TranscriptSource:
    try:
        return TranscriptSource.model_validate(fields)
    except ValidationError as exc:
        reasons = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or 'source'}: {error['msg']}"
            for error in exc.errors()
        )
        raise IngestError(f"Invalid source, nothing was saved. {reasons}") from None


def _require(source_id: str, storage: Storage) -> TranscriptSource:
    source = storage.get_transcript_source(source_id)
    if source is None:
        raise IngestError(f"No transcript source {source_id!r}.")
    return source


def add_source(
    source_id: str,
    kind: str,
    storage: Storage,
    config: Config,
    *,
    enabled: bool = True,
    lookback_days: int = 14,
    locator: dict[str, str] | None = None,
) -> str:
    source = _build(
        source_id=source_id,
        kind=kind,
        enabled=enabled,
        lookback_days=lookback_days,
        locator=locator or {},
    )
    if storage.get_transcript_source(source.source_id):
        raise IngestError(f"Source {source.source_id!r} already exists; use update.")
    added = f"Added {describe(source)}"
    # The folder first: if it cannot be made, no source is left half set up.
    if source.kind is TranscriptSourceKind.FILE_DROP:
        folder = drop_dir(config, source.source_id)
        folder.mkdir(parents=True, exist_ok=True)
        added += f"\nDrop transcripts in {folder}"
    storage.save_transcript_source(source)
    return added


def update_source(
    source_id: str,
    storage: Storage,
    *,
    enabled: bool | None = None,
    lookback_days: int | None = None,
    locator: dict[str, str] | None = None,
) -> str:
    """Change only what is given. A source's kind is fixed: remove and re-add."""
    changes = {
        key: value
        for key, value in (
            ("enabled", enabled),
            ("lookback_days", lookback_days),
            ("locator", locator),
        )
        if value is not None
    }
    if not changes:
        raise IngestError("Nothing to update: give enabled, lookback_days or a locator.")
    source = _build(**{**_require(source_id, storage).model_dump(), **changes})
    storage.save_transcript_source(source)
    return f"Updated {describe(source)}"


def remove_source(source_id: str, storage: Storage) -> str:
    _require(source_id, storage)
    storage.delete_transcript_source(source_id)
    return f"Removed {source_id}. Its history and any dropped files were kept."


def describe(source: TranscriptSource) -> str:
    state = "enabled" if source.enabled else "disabled"
    locator = "".join(f", {key}={value!r}" for key, value in sorted(source.locator.items()))
    return (
        f"{source.source_id} ({source.kind.value}, {state}, "
        f"{source.lookback_days}-day lookback{locator})"
    )


def list_sources(storage: Storage) -> str:
    sources = storage.list_transcript_sources()
    if not sources:
        return "No transcript sources configured."
    return "\n".join(f"- {describe(source)}" for source in sources)


def check_source(source_id: str, storage: Storage, config: Config) -> str:
    """The dry run: what a sweep would fetch. Persists nothing."""
    source = _require(source_id, storage)
    if source.kind is not TranscriptSourceKind.FILE_DROP:
        return (
            f"{describe(source)}\nNot testable yet: the {source.kind.value} adapter is not "
            "built. Nothing was fetched."
        )
    folder = drop_dir(config, source.source_id)
    if folder.is_symlink() or not folder.resolve().is_relative_to(config.inbox_dir.resolve()):
        raise IngestError(f"{folder} leads outside the workspace inbox; nothing was read.")
    since = source.cursor or datetime.now(UTC) - timedelta(days=source.lookback_days)
    would_fetch: list[str] = []
    skipped: list[str] = []
    seen = 0
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in _SUFFIXES:
            skipped.append(f"{path.name} (not a regular .md, .txt or .pdf file)")
            continue
        stat = path.stat()
        if stat.st_size > _MAX_BYTES:
            skipped.append(f"{path.name} (over 10 MB)")
            continue
        modified = datetime.fromtimestamp(stat.st_mtime, UTC)
        known = storage.transcript_ledger_hash(source.source_id, path.name)
        if known is not None:
            if known == hashlib.sha256(path.read_bytes()).hexdigest():
                seen += 1
                continue
            label = "changed"
        elif modified < since:
            skipped.append(f"{path.name} (older than the lookback)")
            continue
        else:
            label = "new"
        would_fetch.append(f"- {modified.date().isoformat()} {path.name} [{label}]")
    lines = [
        describe(source),
        f"Would fetch {len(would_fetch)}; already seen {seen}; skipped {len(skipped)}.",
        *would_fetch,
        *(f"- skipped {item}" for item in skipped),
        "Dry run: nothing was saved.",
    ]
    if not source.enabled:
        lines.insert(1, "This source is disabled: a sweep would not run it.")
    return "\n".join(lines)
