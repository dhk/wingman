"""SQLite persistence: one database file in the workspace (RFC-002)."""

from __future__ import annotations

import json
import sqlite3
from array import array
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Self

from wingman.domain import SourceRecord
from wingman.domain.answer import AnswerRecord
from wingman.domain.artifacts import PublishedArtifact
from wingman.domain.briefing import BriefingSchedule
from wingman.domain.commentary import CommentaryEntry
from wingman.domain.company import CompanyDossier
from wingman.domain.corpus import CorpusDocument
from wingman.domain.delivered_message import DeliveredMessage
from wingman.domain.examples import Example
from wingman.domain.heap import HeapItem
from wingman.domain.introducer_brief import IntroducerBriefState
from wingman.domain.loops import Capture, LoopSession
from wingman.domain.model_usage import ModelUsage
from wingman.domain.names import name_key
from wingman.domain.operator_answer import OperatorAnswer
from wingman.domain.opportunity import AssessmentRun, Opportunity, OpportunityEvent
from wingman.domain.outreach import OutreachBrief
from wingman.domain.person import ExternalDocument, NewsItem, Person, PersonDossier, PersonOrigin
from wingman.domain.persona import Persona
from wingman.domain.pov import PovCard
from wingman.domain.profile import ItemStatus, ProfileItem, ProfileItemKind
from wingman.domain.relationship import RelationshipLogEntry, RelationshipObjective
from wingman.domain.research import CompanySource, NewLinkEvent, ResearchSnapshot
from wingman.domain.source_record import derive_document_key
from wingman.domain.subject import (
    Subject,
    SubjectKind,
    SubjectLogEntry,
    SubjectObjective,
    SubjectRef,
)
from wingman.domain.transcript_source import TranscriptSource
from wingman.domain.values import ValueProfile, ValueView
from wingman.infrastructure.usage_ledger import (
    MODEL_USAGE_INDEX_SQL,
    MODEL_USAGE_SCHEMA,
    MODEL_USAGE_TABLE_SQL,
    flush_pending_usage,
)

_SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS loop_sessions (
    session_id TEXT PRIMARY KEY,
    subject TEXT NOT NULL,
    loop_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    status TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_loop_open ON loop_sessions(subject, loop_id)
    WHERE status = 'open';
CREATE TABLE IF NOT EXISTS goals_plan (
    capture_id TEXT PRIMARY KEY,
    subject TEXT NOT NULL,
    session_id TEXT NOT NULL,
    card_id TEXT NOT NULL,
    payload TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_records (
    record_id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL,
    source_locator TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    document_key TEXT NOT NULL DEFAULT '',
    source_timestamp TEXT,
    ingested_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS profile_items (
    item_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    name_key TEXT NOT NULL,
    status TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_profile_items_key ON profile_items (kind, name_key);
CREATE TABLE IF NOT EXISTS personas (
    persona_id TEXT PRIMARY KEY,
    name_key TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS opportunities (
    opportunity_id TEXT PRIMARY KEY,
    source_record_id TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS corpus_documents (
    doc_id TEXT PRIMARY KEY,
    source_record_id TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS corpus_fts USING fts5(doc_id UNINDEXED, title, body);
CREATE TABLE IF NOT EXISTS people (
    person_id TEXT PRIMARY KEY,
    name_key TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS external_documents (
    doc_id TEXT PRIMARY KEY,
    source_record_id TEXT NOT NULL UNIQUE,
    person_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_external_documents_person ON external_documents (person_id);
CREATE VIRTUAL TABLE IF NOT EXISTS external_fts USING fts5(doc_id UNINDEXED, title, body);
CREATE TABLE IF NOT EXISTS pov_cards (
    card_id TEXT PRIMARY KEY,
    person_id TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS value_profiles (
    profile_id TEXT PRIMARY KEY,
    subject_id TEXT NOT NULL,
    profile_view TEXT NOT NULL DEFAULT 'character',
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (subject_id, profile_view)
);
CREATE TABLE IF NOT EXISTS person_dossiers (
    dossier_id TEXT PRIMARY KEY,
    person_id TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS answers (
    answer_id TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS answers_fts USING fts5(answer_id UNINDEXED, question, answer);
-- One row per changed record, for the changes_since cursor (#504): the
-- write that changes a record stamps it here in the same transaction.
-- Ids only; the caller re-reads what moved. Deletions are marked too.
CREATE TABLE IF NOT EXISTS change_marks (
    kind TEXT NOT NULL,
    record_id TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    PRIMARY KEY (kind, record_id)
);
CREATE INDEX IF NOT EXISTS idx_change_marks_changed_at ON change_marks (changed_at);
CREATE TABLE IF NOT EXISTS digest_actions (
    action_key TEXT PRIMARY KEY,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS action_verdicts (
    action_key TEXT PRIMARY KEY,
    verdict TEXT NOT NULL,
    until TEXT,
    noted_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS watchlist_members (
    list_key TEXT NOT NULL,
    list_name TEXT NOT NULL,
    member_kind TEXT NOT NULL,
    member_name TEXT NOT NULL,
    added_at TEXT NOT NULL,
    PRIMARY KEY (list_key, member_kind, member_name)
);
CREATE TABLE IF NOT EXISTS news_items (
    item_id TEXT PRIMARY KEY,
    person_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_news_items_person ON news_items (person_id);
CREATE TABLE IF NOT EXISTS news_seen (
    person_id TEXT NOT NULL,
    url TEXT NOT NULL,
    seen_at TEXT NOT NULL,
    PRIMARY KEY (person_id, url)
);
CREATE TABLE IF NOT EXISTS outreach_briefs (
    brief_id TEXT PRIMARY KEY,
    person_id TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS company_sources (
    company_key TEXT NOT NULL,
    url TEXT NOT NULL,
    payload TEXT NOT NULL,
    added_at TEXT NOT NULL,
    PRIMARY KEY (company_key, url)
);
CREATE TABLE IF NOT EXISTS research_snapshots (
    company_key TEXT NOT NULL,
    url TEXT NOT NULL,
    payload TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (company_key, url)
);
CREATE TABLE IF NOT EXISTS new_link_events (
    company_key TEXT NOT NULL,
    url TEXT NOT NULL,
    source_url TEXT NOT NULL,
    discovered_at TEXT NOT NULL,
    PRIMARY KEY (company_key, url)
);
-- Job-ish links diffed as new but not yet given a scoring outcome (#481):
-- a link skipped by job_scoring's fetch/judge budget stays here so the next
-- run's scoring sees it again, instead of the research snapshot's baseline
-- (which absorbs every link seen regardless of budget) silently losing it.
-- Cleared the run a link is actually judged, fetch-fails, or judge-fails —
-- only a budget skip keeps a row here.
CREATE TABLE IF NOT EXISTS pending_job_links (
    company_key TEXT NOT NULL,
    url TEXT NOT NULL,
    source_url TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    PRIMARY KEY (company_key, url)
);
CREATE TABLE IF NOT EXISTS dossier_state (
    company_key TEXT PRIMARY KEY,
    last_generated_at TEXT NOT NULL
);
-- A company's open-web deep dive (#350/RFC-059): one row per company,
-- rebuilt rather than versioned, the same lifecycle as person_dossiers.
CREATE TABLE IF NOT EXISTS company_dossiers (
    dossier_id TEXT PRIMARY KEY,
    company_key TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS relationship_objectives (
    objective_id TEXT PRIMARY KEY,
    person_id TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS relationship_log (
    entry_id TEXT PRIMARY KEY,
    person_id TEXT NOT NULL,
    source_record_id TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL,
    happened_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_relationship_log_person ON relationship_log (person_id);
-- Commitments the user marked done (#435): a log entry's id, or a next
-- move's key (which changes when the next move is rewritten).
CREATE TABLE IF NOT EXISTS commitments_done (
    item_key TEXT PRIMARY KEY,
    done_at TEXT NOT NULL
);
-- The opportunity journal (RFC-076, #496): append-only stage changes and
-- working notes. Rows are never updated or deleted by any write path; the
-- latest row with a stage is the opportunity's current stage.
CREATE TABLE IF NOT EXISTS opportunity_journal (
    event_id TEXT PRIMARY KEY,
    opportunity_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    happened_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_opportunity_journal_opportunity
    ON opportunity_journal (opportunity_id);
-- Every assessment of an opportunity, current and superseded (#499). The
-- opportunities row holds the current one; superseded_by links each earlier
-- run to the run that replaced it.
CREATE TABLE IF NOT EXISTS assessment_runs (
    run_id TEXT PRIMARY KEY,
    opportunity_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    superseded_by TEXT
);
CREATE INDEX IF NOT EXISTS assessment_runs_by_opportunity
    ON assessment_runs (opportunity_id, created_at);
-- Stored names that came to share one match key when #635 loosened it.
-- Never merged: the later row keeps a distinct key and is listed here.
CREATE TABLE IF NOT EXISTS name_key_collisions (
    entity TEXT NOT NULL,
    kept TEXT NOT NULL,
    renamed TEXT NOT NULL,
    key TEXT NOT NULL,
    detected_at TEXT NOT NULL
);
-- Which pack file was composed for which opportunity (#498): a lookup,
-- so a custom --out-dir or a later title change no longer hides a pack.
-- Profile claims proposed from one speaker's own turns of a filed call
-- transcript (#394), each waiting for the user to confirm its quote.
-- Nothing here is in the profile until confirmed.
CREATE TABLE IF NOT EXISTS transcript_claim_proposals (
    proposal_id TEXT PRIMARY KEY,
    source_record_id TEXT NOT NULL,
    speaker TEXT NOT NULL,
    status TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS opportunity_packs (
    opportunity_id TEXT NOT NULL,
    path TEXT NOT NULL,
    composed_at TEXT NOT NULL,
    PRIMARY KEY (opportunity_id, path)
);
-- Subjects beyond people (RFC-089, #647). Initiatives and content pieces are
-- records of their own; companies (company_key), opportunities
-- (opportunity_id) and people (person_id) are referenced, never copied.
CREATE TABLE IF NOT EXISTS subjects (
    subject_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    name_key TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (kind, name_key)
);
CREATE TABLE IF NOT EXISTS subject_log (
    entry_id TEXT PRIMARY KEY,
    subject_kind TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    source_record_id TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL,
    happened_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_subject_log_subject ON subject_log (subject_kind, subject_id);
-- One event, several timelines: a log entry (relationship_log, subject_log
-- or opportunity_journal) linked to further subjects.
CREATE TABLE IF NOT EXISTS log_links (
    entry_id TEXT NOT NULL,
    subject_kind TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    label TEXT NOT NULL,
    PRIMARY KEY (entry_id, subject_kind, subject_id)
);
CREATE INDEX IF NOT EXISTS idx_log_links_subject ON log_links (subject_kind, subject_id);
CREATE TABLE IF NOT EXISTS subject_objectives (
    objective_id TEXT PRIMARY KEY,
    subject_kind TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (subject_kind, subject_id)
);
-- Which people or companies a content piece is aimed at.
CREATE TABLE IF NOT EXISTS content_targets (
    content_id TEXT NOT NULL,
    target_kind TEXT NOT NULL,
    target_id TEXT NOT NULL,
    label TEXT NOT NULL,
    added_at TEXT NOT NULL,
    PRIMARY KEY (content_id, target_kind, target_id)
);
CREATE INDEX IF NOT EXISTS idx_content_targets_target ON content_targets (target_kind, target_id);
CREATE TABLE IF NOT EXISTS embeddings (
    doc_id TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector BLOB NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS heap_items (
    item_id TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    added_at TEXT NOT NULL
);
-- Judged examples (#438): a document plus whether it was good or bad, what
-- kind of document it is an example OF, and why. 'kind' and 'verdict' are
-- columns rather than payload-only so filtering is a query, not a scan of
-- every stored document.
CREATE TABLE IF NOT EXISTS examples (
    example_id TEXT PRIMARY KEY,
    verdict TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    saved_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS examples_kind_verdict ON examples (kind, verdict);
-- The commentary corpus (RFC-058, #339). A table of its own, not a profile_items
-- kind, and deliberately without an FTS index joined to corpus_fts: the
-- isolation is structural, so a query that doesn't name this table cannot
-- return commentary no matter what it asks for.
CREATE TABLE IF NOT EXISTS commentary_entries (
    entry_id TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
-- One current published page per kind (issue #355's enabler): updating an
-- artifact in place needs its URL, and a conversation that did not publish
-- it has no other way to know one. Keyed by kind so a re-publish replaces
-- rather than accumulates.
-- The standing briefing's answers (issue #359): kept so changing the time
-- does not mean redoing the interview, and so two people in one workspace
-- get the same briefing. One row; a workspace has one rhythm.
CREATE TABLE IF NOT EXISTS briefing_schedule (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    payload TEXT NOT NULL,
    saved_at TEXT NOT NULL
);
-- Introducer-brief review state: exclusions are standing rules, approvals
-- and edits are the only material that may render. One row per workspace.
CREATE TABLE IF NOT EXISTS introducer_brief_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    payload TEXT NOT NULL,
    saved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS published_artifacts (
    kind TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    published_at TEXT NOT NULL
);
-- Answers to the operator's question of the day (RFC-067, #224). A table of
-- its own for the same structural reason commentary_entries is one: an
-- answer is the person's own words but was PROMPTED by whoever will read
-- it, so it must never be reachable from an evidence path. No FTS index, no
-- ProfileItemKind — a query that does not name this table cannot return an
-- answer no matter what it asks for.
CREATE TABLE IF NOT EXISTS operator_answers (
    answer_id TEXT PRIMARY KEY,
    question_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
-- Every operator message this account was actually shown (RFC-070, #382).
-- The seen-marker file records only the last id, and the text lives in a
-- shared file the operator replaces, so without this row a delivered
-- message is unrecoverable the moment it stops being current — which is
-- usually exactly when somebody asks what it said. Keyed by the broadcast
-- id so a re-delivery (the seen-marker could not be written, so the message
-- was shown again) records nothing new.
CREATE TABLE IF NOT EXISTS delivered_messages (
    message_id TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    delivered_at TEXT NOT NULL
);
-- Configured transcript sources and what each has already offered (RFC-094).
-- Removing a source keeps its ledger, so re-adding it does not re-propose.
CREATE TABLE IF NOT EXISTS transcript_sources (
    source_id TEXT PRIMARY KEY,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS transcript_sources_ledger (
    source_id TEXT NOT NULL,
    external_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    status TEXT NOT NULL,
    person_ids TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (source_id, external_id)
);
-- One row per version of an original ever kept, so an upstream edit never
-- overwrites what was there before. started_at and attendees serve the
-- same-call-from-two-sources check.
CREATE TABLE IF NOT EXISTS transcript_originals (
    source_id TEXT NOT NULL,
    external_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    started_at TEXT,
    link TEXT NOT NULL DEFAULT '',
    attendees TEXT NOT NULL DEFAULT '[]',
    expired INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (source_id, external_id, content_hash)
);
-- All that is kept of a health-related recording.
CREATE TABLE IF NOT EXISTS transcript_links (
    source_id TEXT NOT NULL,
    external_id TEXT NOT NULL,
    link TEXT NOT NULL,
    meeting_date TEXT NOT NULL,
    PRIMARY KEY (source_id, external_id)
);
"""
    + MODEL_USAGE_SCHEMA
)


class DuplicateRecordError(Exception):
    """Raised when inserting a record whose ID already exists (records are immutable)."""


class CorpusSearchError(Exception):
    """The search query could not be parsed by the full-text index."""


class Storage:
    """Persistence for Wingman records. Source records are insert-only, never updated."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._conn = sqlite3.connect(db_path)
        self._migrate_model_usage_payers()
        self._conn.executescript(_SCHEMA)
        self._migrate_document_key()
        self._migrate_value_profile_view()
        self._migrate_about_retention()
        self._migrate_name_keys()
        self._conn.commit()

    def _migrate_model_usage_payers(self) -> None:
        """Ledgers created earlier on the #557 branch reject the 'offline' payer.

        That CHECK never shipped, so only a development database can carry
        it. SQLite cannot alter a CHECK, so the table is rebuilt and copied
        (the same recipe as '_migrate_value_profile_view'); rows are kept
        byte-for-byte. A ledger with no CHECK at all already accepts
        'offline' and is left alone.
        """
        row = self._conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='model_usage'"
        ).fetchone()
        if row is None or "CHECK" not in row[0] or "'offline'" in row[0]:
            return
        columns = (
            "usage_id, recorded_at, capability, provider, model, payer, input_tokens, "
            "output_tokens, cache_read_tokens, cache_write_tokens, search_result_count, "
            "latency_ms, caller_name"
        )
        self._conn.executescript(
            "BEGIN;\n"
            "ALTER TABLE model_usage RENAME TO model_usage_pre_offline;\n"
            "DROP INDEX IF EXISTS idx_model_usage_recorded_at;\n"
            f"{MODEL_USAGE_TABLE_SQL};\n"
            f"INSERT INTO model_usage ({columns}) SELECT {columns} FROM model_usage_pre_offline;\n"
            "DROP TABLE model_usage_pre_offline;\n"
            f"{MODEL_USAGE_INDEX_SQL};\n"
            "COMMIT;\n"
        )

    def _migrate_about_retention(self) -> None:
        """Enable existing about sources once (#463), preserving future opt-outs.

        Legacy False cannot distinguish a default from a deliberate opt-out;
        this one-time change is the approved product migration. Update raw
        payloads to preserve fields from other releases and leave snapshots
        untouched. The marker and updates commit together; the marker insert
        serializes concurrent openers before either reads source payloads.
        """
        self._conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)")
        inserted = self._conn.execute(
            "INSERT OR IGNORE INTO schema_migrations (name) VALUES (?)",
            ("463_about_retention",),
        )
        if not inserted.rowcount:
            return
        rows = self._conn.execute(
            "SELECT company_key, url, payload FROM company_sources"
        ).fetchall()
        for key, url, raw in rows:
            payload = json.loads(raw)
            if (payload.get("label") or "").strip().casefold() != "about":
                continue
            if payload.get("retain") is True:
                continue
            payload["retain"] = True
            self._conn.execute(
                "UPDATE company_sources SET payload = ? WHERE company_key = ? AND url = ?",
                (json.dumps(payload), key, url),
            )

    def _migrate_name_keys(self) -> None:
        """Re-key every stored name with the loose key (#635), once.

        People, personas, profile items, initiatives and content pieces are
        re-keyed row by row; company keys are re-keyed as one mapping across
        every table and payload that holds one, so references stay joined.
        Nothing is merged. Where two stored names now fold to one key, the
        oldest keeps it and each later one gets the key plus a ' #' and its
        own id (or old key), stays reachable under it, and is recorded in
        name_key_collisions for the user to rename or merge.
        """
        self._conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)")
        inserted = self._conn.execute(
            "INSERT OR IGNORE INTO schema_migrations (name) VALUES (?)", ("635_name_keys",)
        )
        if not inserted.rowcount:
            return
        now = datetime.now(UTC).isoformat()

        def collide(entity: str, kept: str, renamed: str, key: str) -> None:
            self._conn.execute(
                "INSERT INTO name_key_collisions (entity, kept, renamed, key, detected_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (entity, kept, renamed, key, now),
            )

        # Row-keyed tables: (table, id column, scope columns, unique?)
        for table, id_col, scope, unique in (
            ("people", "person_id", (), True),
            ("personas", "persona_id", (), True),
            ("subjects", "subject_id", ("kind",), True),
            ("profile_items", "item_id", ("kind",), False),
        ):
            cols = ", ".join((id_col, *scope))
            rows = self._conn.execute(
                f"SELECT {cols}, payload FROM {table} ORDER BY created_at, rowid"  # noqa: S608
            ).fetchall()
            taken: dict[tuple[str, ...], str] = {}
            updates = []
            for row in rows:
                row_id, scoped, raw = row[0], tuple(row[1:-1]), row[-1]
                display = str(json.loads(raw).get("name", ""))
                key = name_key(display)
                if unique and (*scoped, key) in taken:
                    collide(table, taken[(*scoped, key)], display, key)
                    key = f"{key} #{row_id[:8]}"
                taken.setdefault((*scoped, key), display)
                updates.append((key, row_id))
            # Two passes, so a unique index never sees a transient duplicate.
            self._conn.executemany(
                f"UPDATE {table} SET name_key = 'pending:' || {id_col} WHERE {id_col} = ?",  # noqa: S608
                [(row_id,) for _, row_id in updates],
            )
            self._conn.executemany(
                f"UPDATE {table} SET name_key = ? WHERE {id_col} = ?",  # noqa: S608
                updates,
            )

        # Company keys: one mapping, old key -> new key, applied everywhere.
        company_tables = (
            "company_sources",
            "research_snapshots",
            "new_link_events",
            "pending_job_links",
            "dossier_state",
            "company_dossiers",
        )
        olds: set[str] = set()
        for table in company_tables:
            olds |= {
                row[0]
                for row in self._conn.execute(f"SELECT DISTINCT company_key FROM {table}")  # noqa: S608
            }
        for table in ("subject_log", "log_links", "subject_objectives"):
            olds |= {
                row[0]
                for row in self._conn.execute(
                    f"SELECT DISTINCT subject_id FROM {table} WHERE subject_kind = 'company'"  # noqa: S608
                )
            }
        olds |= {
            row[0]
            for row in self._conn.execute(
                "SELECT DISTINCT target_id FROM content_targets WHERE target_kind = 'company'"
            )
        }
        # A company's feed anchor (RFC-029) and its synthesized themes card
        # are stored under '__company__<key>', derived from the key at read
        # time. A company known only through them still needs re-keying.
        prefix = "__company__"
        for table in ("people", "pov_cards"):
            olds |= {
                row[0][len(prefix) :]
                for row in self._conn.execute(
                    f"SELECT DISTINCT person_id FROM {table} WHERE substr(person_id, 1, ?) = ?",  # noqa: S608
                    (len(prefix), prefix),
                )
            }
        mapping: dict[str, str] = {}
        by_new: dict[str, str] = {}
        for old in sorted(olds):
            new = name_key(old)
            if new in by_new and by_new[new] != old:
                collide("companies", by_new[new], old, new)
                new = f"{new} #{old}"
            by_new.setdefault(new, old)
            mapping[old] = new
        changed = {old: new for old, new in mapping.items() if old != new}
        if not changed:
            return
        for table in company_tables:
            no_payload = table in {"dossier_state", "new_link_events", "pending_job_links"}
            payload_col = "NULL" if no_payload else "payload"
            rows = self._conn.execute(
                f"SELECT rowid, company_key, {payload_col} FROM {table}"  # noqa: S608
            ).fetchall()
            for rowid, old, raw in rows:
                if old not in changed:
                    continue
                payload = raw
                if raw is not None:
                    data = json.loads(raw)
                    if data.get("company_key") == old:
                        data["company_key"] = changed[old]
                        payload = json.dumps(data)
                if raw is None:
                    self._conn.execute(
                        f"UPDATE {table} SET company_key = ? WHERE rowid = ?",  # noqa: S608
                        (changed[old], rowid),
                    )
                else:
                    self._conn.execute(
                        f"UPDATE {table} SET company_key = ?, payload = ? WHERE rowid = ?",  # noqa: S608
                        (changed[old], payload, rowid),
                    )
        for table, has_payload in (
            ("subject_log", True),
            ("subject_objectives", True),
            ("log_links", False),
        ):
            select = "rowid, subject_id, payload" if has_payload else "rowid, subject_id, NULL"
            rows = self._conn.execute(
                f"SELECT {select} FROM {table} WHERE subject_kind = 'company'"  # noqa: S608
            ).fetchall()
            for rowid, old, raw in rows:
                if old not in changed:
                    continue
                if has_payload:
                    data = json.loads(raw)
                    subject = data.get("subject") or {}
                    if subject.get("subject_id") == old:
                        subject["subject_id"] = changed[old]
                    self._conn.execute(
                        f"UPDATE {table} SET subject_id = ?, payload = ? WHERE rowid = ?",  # noqa: S608
                        (changed[old], json.dumps(data), rowid),
                    )
                else:
                    self._conn.execute(
                        f"UPDATE {table} SET subject_id = ? WHERE rowid = ?",  # noqa: S608
                        (changed[old], rowid),
                    )

        for rowid, old in self._conn.execute(
            "SELECT rowid, target_id FROM content_targets WHERE target_kind = 'company'"
        ).fetchall():
            if old in changed:
                self._conn.execute(
                    "UPDATE content_targets SET target_id = ? WHERE rowid = ?",
                    (changed[old], rowid),
                )

        # Re-id the anchor, its themes card, and everything filed under that
        # id, as a company rename does (research.rename_company).
        person_tables = [
            table
            for (table,) in self._conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
            if "person_id" in {row[1] for row in self._conn.execute(f"PRAGMA table_info({table})")}  # noqa: S608
        ]
        for old, new in changed.items():
            old_id, new_id = prefix + old, prefix + new
            for table in person_tables:
                columns = {
                    row[1]
                    for row in self._conn.execute(f"PRAGMA table_info({table})")  # noqa: S608
                }
                if "payload" in columns:
                    rows = self._conn.execute(
                        f"SELECT rowid, payload FROM {table} WHERE person_id = ?",  # noqa: S608
                        (old_id,),
                    ).fetchall()
                    for rowid, raw in rows:
                        data = json.loads(raw)
                        if data.get("person_id") == old_id:
                            data["person_id"] = new_id
                        self._conn.execute(
                            f"UPDATE {table} SET person_id = ?, payload = ? WHERE rowid = ?",  # noqa: S608
                            (new_id, json.dumps(data), rowid),
                        )
                else:
                    self._conn.execute(
                        f"UPDATE {table} SET person_id = ? WHERE person_id = ?",  # noqa: S608
                        (new_id, old_id),
                    )

    def list_name_key_collisions(self) -> list[tuple[str, str, str, str]]:
        """(entity, kept name, renamed name, shared key) recorded by #635's migration."""
        return [
            (row[0], row[1], row[2], row[3])
            for row in self._conn.execute(
                "SELECT entity, kept, renamed, key FROM name_key_collisions ORDER BY rowid"
            )
        ]

    def _migrate_document_key(self) -> None:
        """Pre-RFC-028 databases lack source_records.document_key: add and backfill.

        The backfill derives each record's document identity from its
        locator's basename — the same derivation new records use — so
        lineage works retroactively for documents already ingested.
        """
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(source_records)")}
        if "document_key" in columns:
            return
        self._conn.execute(
            "ALTER TABLE source_records ADD COLUMN document_key TEXT NOT NULL DEFAULT ''"
        )
        rows = self._conn.execute("SELECT record_id, source_locator FROM source_records").fetchall()
        for record_id, locator in rows:
            self._conn.execute(
                "UPDATE source_records SET document_key = ? WHERE record_id = ?",
                (derive_document_key(locator), record_id),
            )

    def _migrate_value_profile_view(self) -> None:
        """Pre-#356 databases key a value profile on subject_id ALONE.

        A second reading of the same captures (`domain.values.ValueView`)
        has to live beside the first, so uniqueness moves from `subject_id`
        to `(subject_id, profile_view)`. SQLite cannot drop the column-level
        UNIQUE the old table declared, so the table is rebuilt and copied —
        the standard SQLite recipe, not a clever one.

        Existing rows are stamped `character`, which is what they are: the
        only reading that existed. The payload needs no touching —
        `ValueProfile.view` defaults to CHARACTER, so an old row
        deserializes to exactly the profile it always was.

        Without this, saving a work profile would hit the old UNIQUE and
        REPLACE the character profile on the same subject: two views
        silently overwriting each other, in a table whose whole lifecycle
        is "one current artefact, rebuilt in place".
        """
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(value_profiles)")}
        if "profile_view" in columns:
            return
        self._conn.executescript(
            """
            CREATE TABLE value_profiles_migrated (
                profile_id TEXT PRIMARY KEY,
                subject_id TEXT NOT NULL,
                profile_view TEXT NOT NULL DEFAULT 'character',
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE (subject_id, profile_view)
            );
            INSERT INTO value_profiles_migrated
                (profile_id, subject_id, profile_view, payload, created_at)
                SELECT profile_id, subject_id, 'character', payload, created_at
                FROM value_profiles;
            DROP TABLE value_profiles;
            ALTER TABLE value_profiles_migrated RENAME TO value_profiles;
            """
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def get_loop_session(self, session_id: str, subject: str) -> LoopSession | None:
        row = self._conn.execute(
            "SELECT payload FROM loop_sessions WHERE session_id = ? AND subject = ?",
            (session_id, subject),
        ).fetchone()
        return LoopSession.model_validate_json(row[0]) if row else None

    def open_loop_session(self, subject: str, loop_id: str) -> LoopSession | None:
        row = self._conn.execute(
            "SELECT payload FROM loop_sessions WHERE subject = ? AND loop_id = ? AND status = 'open'",
            (subject, loop_id),
        ).fetchone()
        return LoopSession.model_validate_json(row[0]) if row else None

    def create_loop_session(self, session: LoopSession) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO loop_sessions VALUES (?, ?, ?, ?, ?, ?)",
                (
                    session.session_id,
                    session.subject,
                    session.definition.id,
                    session.revision,
                    session.status,
                    session.model_dump_json(),
                ),
            )

    def commit_loop_step(
        self, session: LoopSession, expected_revision: int, captures: list[Capture]
    ) -> None:
        """CAS and captures are one transaction: stale confirmations cannot write."""
        if any(c.store not in session.definition.writes for c in captures):
            raise ValueError("loop attempted an undeclared store")
        if any(
            c.subject != session.subject or c.session_id != session.session_id for c in captures
        ):
            raise ValueError("capture scope does not match session")
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE loop_sessions SET revision = ?, status = ?, payload = ? "
                "WHERE session_id = ? AND subject = ? AND revision = ?",
                (
                    session.revision,
                    session.status,
                    session.model_dump_json(),
                    session.session_id,
                    session.subject,
                    expected_revision,
                ),
            )
            if cursor.rowcount != 1:
                raise ValueError("session changed; resume and review the current card")
            self._conn.executemany(
                "INSERT INTO goals_plan VALUES (?, ?, ?, ?, ?)",
                [
                    (c.capture_id, c.subject, c.session_id, c.card_id, c.model_dump_json())
                    for c in captures
                ],
            )

    def list_goals_plan(self, subject: str) -> list[Capture]:
        return [
            Capture.model_validate_json(row[0])
            for row in self._conn.execute(
                "SELECT payload FROM goals_plan WHERE subject = ? ORDER BY rowid", (subject,)
            )
        ]

    def close(self) -> None:
        self._conn.close()
        # This connection may have been the lock that deferred a usage row
        # (an uncommitted write while a model call returned). It is gone
        # now, so write those rows rather than leaving them to exit.
        try:
            flush_pending_usage(self._db_path)
        except Exception:  # noqa: BLE001, S110 — accounting never breaks a close
            pass

    def add_source_record(self, record: SourceRecord) -> None:
        try:
            self._conn.execute(
                "INSERT INTO source_records"
                " (record_id, source_type, source_locator, content_hash, document_key,"
                " source_timestamp, ingested_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    record.record_id,
                    record.source_type,
                    record.source_locator,
                    record.content_hash,
                    record.document_key,
                    record.source_timestamp.isoformat() if record.source_timestamp else None,
                    record.ingested_at.isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(
                f"source record {record.record_id} already exists; "
                "records are immutable — ingest a correction as a new record"
            ) from exc
        self._conn.commit()

    def get_source_record(self, record_id: str) -> SourceRecord | None:
        cursor = self._conn.execute(
            "SELECT record_id, source_type, source_locator, content_hash, document_key,"
            " source_timestamp, ingested_at FROM source_records WHERE record_id = ?",
            (record_id,),
        )
        row: tuple[str, str, str, str, str, str | None, str] | None = cursor.fetchone()
        if row is None:
            return None
        return SourceRecord(
            record_id=row[0],
            source_type=row[1],
            source_locator=row[2],
            content_hash=row[3],
            document_key=row[4],
            source_timestamp=datetime.fromisoformat(row[5]) if row[5] else None,
            ingested_at=datetime.fromisoformat(row[6]),
        )

    def record_ids_for_document(self, document_key: str, exclude_record_id: str = "") -> set[str]:
        """Every source record that is a version of this document (RFC-028)."""
        if not document_key:
            return set()
        cursor = self._conn.execute(
            "SELECT record_id FROM source_records WHERE document_key = ? AND record_id != ?",
            (document_key, exclude_record_id),
        )
        return {row[0] for row in cursor.fetchall()}

    def get_source_record_by_hash(self, content_hash: str) -> SourceRecord | None:
        cursor = self._conn.execute(
            "SELECT record_id FROM source_records WHERE content_hash = ? ORDER BY ingested_at"
            " LIMIT 1",
            (content_hash,),
        )
        row: tuple[str] | None = cursor.fetchone()
        return self.get_source_record(row[0]) if row else None

    def count_source_records(self) -> int:
        cursor = self._conn.execute("SELECT COUNT(*) FROM source_records")
        count: int = cursor.fetchone()[0]
        return count

    def latest_ingested_at(self) -> datetime | None:
        cursor = self._conn.execute("SELECT MAX(ingested_at) FROM source_records")
        value: str | None = cursor.fetchone()[0]
        return datetime.fromisoformat(value) if value else None

    def add_profile_item(self, item: ProfileItem) -> None:
        try:
            self._conn.execute(
                "INSERT INTO profile_items (item_id, kind, name_key, status, payload, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    item.item_id,
                    item.kind.value,
                    item.name_key,
                    item.status.value,
                    item.model_dump_json(),
                    item.extracted_at.isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(
                f"profile item {item.item_id} already exists; corrections create new items"
            ) from exc
        self._conn.commit()

    def find_active_item(self, kind: ProfileItemKind, key: str) -> ProfileItem | None:
        cursor = self._conn.execute(
            "SELECT payload FROM profile_items WHERE kind = ? AND name_key = ? AND status = ?"
            " ORDER BY created_at DESC LIMIT 1",
            (kind.value, name_key(key), ItemStatus.ACTIVE.value),
        )
        row: tuple[str] | None = cursor.fetchone()
        return ProfileItem.model_validate_json(row[0]) if row else None

    def update_profile_item(self, item: ProfileItem) -> None:
        # 'kind' and 'name_key' are columns AND live in the payload, and the
        # two are read by different callers: list_profile_items decodes the
        # payload, while dedup/supersede queries WHERE kind = ? AND name_key = ?
        # against the columns. Writing only the payload leaves an item that
        # looks changed everywhere a human checks while the dedup machinery
        # still matches the old values — a silent half-apply with no symptom
        # until a later ingest collides with a row that no longer presents as
        # that kind (#273). Write all four together.
        cursor = self._conn.execute(
            "UPDATE profile_items SET kind = ?, name_key = ?, status = ?, payload = ? "
            "WHERE item_id = ?",
            (
                item.kind.value,
                item.name_key,
                item.status.value,
                item.model_dump_json(),
                item.item_id,
            ),
        )
        if cursor.rowcount == 0:
            raise KeyError(f"profile item {item.item_id} does not exist")
        self._conn.commit()

    def get_profile_item(self, item_id: str) -> ProfileItem | None:
        cursor = self._conn.execute(
            "SELECT payload FROM profile_items WHERE item_id = ?", (item_id,)
        )
        row: tuple[str] | None = cursor.fetchone()
        return ProfileItem.model_validate_json(row[0]) if row else None

    def delete_profile_item(self, item_id: str) -> bool:
        cursor = self._conn.execute("DELETE FROM profile_items WHERE item_id = ?", (item_id,))
        self._conn.commit()
        return cursor.rowcount > 0

    def clear_profile_items(self) -> int:
        cursor = self._conn.execute("DELETE FROM profile_items")
        self._conn.commit()
        return cursor.rowcount

    def list_profile_items(self) -> list[ProfileItem]:
        cursor = self._conn.execute(
            "SELECT payload FROM profile_items ORDER BY created_at, item_id"
        )
        return [ProfileItem.model_validate_json(row[0]) for row in cursor.fetchall()]

    def count_profile_items(self) -> int:
        cursor = self._conn.execute("SELECT COUNT(*) FROM profile_items")
        count: int = cursor.fetchone()[0]
        return count

    def add_persona(self, persona: Persona) -> None:
        try:
            self._conn.execute(
                "INSERT INTO personas (persona_id, name_key, payload, created_at)"
                " VALUES (?, ?, ?, ?)",
                (
                    persona.persona_id,
                    persona.name_key,
                    persona.model_dump_json(),
                    persona.created_at.isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(f"a persona named {persona.name!r} already exists") from exc
        self._conn.commit()

    def get_persona(self, persona_id: str) -> Persona | None:
        cursor = self._conn.execute(
            "SELECT payload FROM personas WHERE persona_id = ?", (persona_id,)
        )
        row: tuple[str] | None = cursor.fetchone()
        return Persona.model_validate_json(row[0]) if row else None

    def find_persona_by_name(self, name: str) -> Persona | None:
        cursor = self._conn.execute(
            "SELECT payload FROM personas WHERE name_key = ?", (name_key(name),)
        )
        row: tuple[str] | None = cursor.fetchone()
        return Persona.model_validate_json(row[0]) if row else None

    def list_personas(self) -> list[Persona]:
        cursor = self._conn.execute("SELECT payload FROM personas ORDER BY created_at")
        return [Persona.model_validate_json(row[0]) for row in cursor.fetchall()]

    def _mark_changed(self, kind: str, record_id: str) -> None:
        """Stamp a record as changed now, for changes_since (#504).

        Called inside the writing method, before its commit, so a change
        and its mark land together.
        """
        self._conn.execute(
            "INSERT INTO change_marks (kind, record_id, changed_at) VALUES (?, ?, ?)"
            " ON CONFLICT(kind, record_id) DO UPDATE SET changed_at = excluded.changed_at",
            (kind, record_id, datetime.now(UTC).isoformat()),
        )

    def changed_since(self, since: datetime) -> dict[str, list[str]]:
        """Ids changed at or after `since`, by kind, oldest change first (#504)."""
        cursor = self._conn.execute(
            "SELECT kind, record_id FROM change_marks WHERE changed_at >= ?"
            " ORDER BY changed_at, kind, record_id",
            (since.astimezone(UTC).isoformat(),),
        )
        changed: dict[str, list[str]] = {}
        for kind, record_id in cursor.fetchall():
            changed.setdefault(kind, []).append(record_id)
        return changed

    def save_opportunity(self, opportunity: Opportunity) -> None:
        """Insert or replace the opportunity for its source record (assessments evolve).

        An opportunity already stored under this id is updated in place, its
        source record included: a re-fetched posting (#499) is a new source
        record for the same opportunity.
        """
        known = self._conn.execute(
            "SELECT 1 FROM opportunities WHERE opportunity_id = ?",
            (opportunity.opportunity_id,),
        ).fetchone()
        if known is not None:
            self._conn.execute(
                "UPDATE opportunities SET source_record_id = ?, title = ?, status = ?,"
                " payload = ? WHERE opportunity_id = ?",
                (
                    opportunity.source_record_id,
                    opportunity.title,
                    opportunity.status.value,
                    opportunity.model_dump_json(),
                    opportunity.opportunity_id,
                ),
            )
            self._mark_changed("opportunity", opportunity.opportunity_id)
            self._conn.commit()
            return
        self._conn.execute(
            "INSERT INTO opportunities"
            " (opportunity_id, source_record_id, title, status, payload, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(source_record_id) DO UPDATE SET"
            " title = excluded.title, status = excluded.status, payload = excluded.payload",
            (
                opportunity.opportunity_id,
                opportunity.source_record_id,
                opportunity.title,
                opportunity.status.value,
                opportunity.model_dump_json(),
                opportunity.created_at.isoformat(),
            ),
        )
        # The row keeps the id it was first saved under (the conflict is on
        # source_record_id), so mark that id, not a fresh one.
        row = self._conn.execute(
            "SELECT opportunity_id FROM opportunities WHERE source_record_id = ?",
            (opportunity.source_record_id,),
        ).fetchone()
        self._mark_changed("opportunity", row[0])
        self._conn.commit()

    def add_transcript_claim_proposal(
        self, proposal_id: str, source_record_id: str, speaker: str, payload: str
    ) -> None:
        self._conn.execute(
            "INSERT INTO transcript_claim_proposals"
            " (proposal_id, source_record_id, speaker, status, payload, created_at)"
            " VALUES (?, ?, ?, 'pending', ?, ?)",
            (proposal_id, source_record_id, speaker, payload, datetime.now(UTC).isoformat()),
        )
        self._conn.commit()

    def list_transcript_claim_proposals(
        self, status: str = "pending"
    ) -> list[tuple[str, str, str, str]]:
        """(proposal_id, source_record_id, speaker, payload), oldest first (#394)."""
        return [
            (row[0], row[1], row[2], row[3])
            for row in self._conn.execute(
                "SELECT proposal_id, source_record_id, speaker, payload"
                " FROM transcript_claim_proposals WHERE status = ? ORDER BY created_at, rowid",
                (status,),
            )
        ]

    def set_transcript_claim_status(self, proposal_id: str, status: str) -> bool:
        cursor = self._conn.execute(
            "UPDATE transcript_claim_proposals SET status = ?"
            " WHERE proposal_id = ? AND status = 'pending'",
            (status, proposal_id),
        )
        self._conn.commit()
        return cursor.rowcount == 1

    def record_assessment_run(self, run: AssessmentRun) -> None:
        """Append a run and mark the opportunity's previous current run superseded (#499)."""
        self._conn.execute(
            "UPDATE assessment_runs SET superseded_by = ?"
            " WHERE opportunity_id = ? AND superseded_by IS NULL",
            (run.run_id, run.opportunity_id),
        )
        self._conn.execute(
            "INSERT INTO assessment_runs (run_id, opportunity_id, payload, created_at,"
            " superseded_by) VALUES (?, ?, ?, ?, NULL)",
            (run.run_id, run.opportunity_id, run.model_dump_json(), run.created_at.isoformat()),
        )
        self._conn.commit()

    def list_assessment_runs(self, opportunity_id: str) -> list[AssessmentRun]:
        """One opportunity's runs, oldest first; the last is current (#499)."""
        cursor = self._conn.execute(
            "SELECT payload, superseded_by FROM assessment_runs WHERE opportunity_id = ?"
            " ORDER BY created_at, rowid",
            (opportunity_id,),
        )
        # superseded_by lives in its own column, set when a later run lands.
        return [
            AssessmentRun.model_validate_json(row[0]).model_copy(update={"superseded_by": row[1]})
            for row in cursor.fetchall()
        ]

    def count_assessment_runs(self) -> dict[str, int]:
        """Runs per opportunity id, for the listing's re-assessment count (#499)."""
        cursor = self._conn.execute(
            "SELECT opportunity_id, COUNT(*) FROM assessment_runs GROUP BY opportunity_id"
        )
        return {row[0]: int(row[1]) for row in cursor.fetchall()}

    def find_opportunity_by_source(self, source_record_id: str) -> Opportunity | None:
        cursor = self._conn.execute(
            "SELECT payload FROM opportunities WHERE source_record_id = ?",
            (source_record_id,),
        )
        row: tuple[str] | None = cursor.fetchone()
        return Opportunity.model_validate_json(row[0]) if row else None

    def list_opportunities(self) -> list[Opportunity]:
        cursor = self._conn.execute("SELECT payload FROM opportunities ORDER BY created_at")
        return [Opportunity.model_validate_json(row[0]) for row in cursor.fetchall()]

    def count_opportunities(self) -> int:
        cursor = self._conn.execute("SELECT COUNT(*) FROM opportunities")
        count: int = cursor.fetchone()[0]
        return count

    def get_opportunity(self, opportunity_id: str) -> Opportunity | None:
        cursor = self._conn.execute(
            "SELECT payload FROM opportunities WHERE opportunity_id = ?", (opportunity_id,)
        )
        row: tuple[str] | None = cursor.fetchone()
        return Opportunity.model_validate_json(row[0]) if row else None

    def record_opportunity_pack(
        self, opportunity_id: str, path: str, composed_at: datetime
    ) -> None:
        """Record that a pack file was composed for an opportunity (#498)."""
        self._conn.execute(
            "INSERT INTO opportunity_packs (opportunity_id, path, composed_at) VALUES (?, ?, ?)"
            " ON CONFLICT(opportunity_id, path) DO UPDATE SET composed_at = excluded.composed_at",
            (opportunity_id, path, composed_at.isoformat()),
        )
        # A new pack changes the opportunity's row ("pack composed"), so a
        # changes_since caller must re-read it (#738).
        self._mark_changed("opportunity", opportunity_id)
        self._conn.commit()

    def list_opportunity_pack_paths(self, opportunity_id: str) -> list[str]:
        """Pack files recorded for one opportunity, oldest first (#498)."""
        cursor = self._conn.execute(
            "SELECT path FROM opportunity_packs WHERE opportunity_id = ? ORDER BY composed_at",
            (opportunity_id,),
        )
        return [row[0] for row in cursor.fetchall()]

    def add_opportunity_event(self, event: OpportunityEvent) -> None:
        """Append one journal event (RFC-076). There is no update or delete."""
        try:
            self._conn.execute(
                "INSERT INTO opportunity_journal (event_id, opportunity_id, payload, happened_at)"
                " VALUES (?, ?, ?, ?)",
                (
                    event.event_id,
                    event.opportunity_id,
                    event.model_dump_json(),
                    event.happened_at.isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(f"journal event {event.event_id} already exists") from exc
        self._mark_changed("opportunity", event.opportunity_id)
        self._conn.commit()

    def list_opportunity_events(self, opportunity_id: str | None = None) -> list[OpportunityEvent]:
        """Journal events, oldest first — one opportunity's, or every one."""
        if opportunity_id is None:
            cursor = self._conn.execute(
                "SELECT payload FROM opportunity_journal ORDER BY happened_at, rowid"
            )
        else:
            cursor = self._conn.execute(
                "SELECT payload FROM opportunity_journal WHERE opportunity_id = ?"
                " ORDER BY happened_at, rowid",
                (opportunity_id,),
            )
        return [OpportunityEvent.model_validate_json(row[0]) for row in cursor.fetchall()]

    def get_opportunity_event(self, event_id: str) -> OpportunityEvent | None:
        row = self._conn.execute(
            "SELECT payload FROM opportunity_journal WHERE event_id = ?", (event_id,)
        ).fetchone()
        return OpportunityEvent.model_validate_json(row[0]) if row else None

    def add_subject(self, subject: Subject) -> None:
        try:
            self._conn.execute(
                "INSERT INTO subjects (subject_id, kind, name_key, payload, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    subject.subject_id,
                    subject.kind.value,
                    subject.name_key,
                    subject.model_dump_json(),
                    subject.created_at.isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(
                f"a {subject.kind.value} named {subject.name!r} already exists"
            ) from exc
        self._conn.commit()

    def find_subject(self, kind: SubjectKind, key: str) -> Subject | None:
        row = self._conn.execute(
            "SELECT payload FROM subjects WHERE kind = ? AND name_key = ?",
            (kind.value, name_key(key)),
        ).fetchone()
        return Subject.model_validate_json(row[0]) if row else None

    def list_subjects(self, kind: SubjectKind | None = None) -> list[Subject]:
        if kind is None:
            cursor = self._conn.execute("SELECT payload FROM subjects ORDER BY kind, name_key")
        else:
            cursor = self._conn.execute(
                "SELECT payload FROM subjects WHERE kind = ? ORDER BY name_key", (kind.value,)
            )
        return [Subject.model_validate_json(row[0]) for row in cursor.fetchall()]

    def add_subject_log_entry(self, entry: SubjectLogEntry) -> None:
        try:
            self._conn.execute(
                "INSERT INTO subject_log"
                " (entry_id, subject_kind, subject_id, source_record_id, payload, happened_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    entry.entry_id,
                    entry.subject.kind.value,
                    entry.subject.subject_id,
                    entry.source_record_id,
                    entry.model_dump_json(),
                    entry.happened_at.isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(
                f"log entry for source {entry.source_record_id} already exists"
            ) from exc
        self._conn.commit()

    def list_subject_log_entries(self, ref: SubjectRef | None = None) -> list[SubjectLogEntry]:
        if ref is None:
            cursor = self._conn.execute(
                "SELECT payload FROM subject_log ORDER BY happened_at, entry_id"
            )
        else:
            cursor = self._conn.execute(
                "SELECT payload FROM subject_log WHERE subject_kind = ? AND subject_id = ?"
                " ORDER BY happened_at, entry_id",
                ref.key(),
            )
        return [SubjectLogEntry.model_validate_json(row[0]) for row in cursor.fetchall()]

    def get_subject_log_entry(self, entry_id: str) -> SubjectLogEntry | None:
        row = self._conn.execute(
            "SELECT payload FROM subject_log WHERE entry_id = ?", (entry_id,)
        ).fetchone()
        return SubjectLogEntry.model_validate_json(row[0]) if row else None

    @staticmethod
    def _log_entry(person_id: str, payload: str) -> RelationshipLogEntry:
        """A log entry with the relational owner: merge_person re-keys the
        person_id column but not the serialized payload, so the column is
        the authoritative owner and the payload's copy may name a person
        who no longer exists."""
        entry = RelationshipLogEntry.model_validate_json(payload)
        if entry.person_id != person_id:
            entry = entry.model_copy(update={"person_id": person_id})
        return entry

    def get_log_entry(self, entry_id: str) -> RelationshipLogEntry | None:
        row = self._conn.execute(
            "SELECT person_id, payload FROM relationship_log WHERE entry_id = ?", (entry_id,)
        ).fetchone()
        return self._log_entry(row[0], row[1]) if row else None

    def add_log_links(self, entry_id: str, refs: Iterable[SubjectRef]) -> None:
        self._conn.executemany(
            "INSERT OR IGNORE INTO log_links (entry_id, subject_kind, subject_id, label)"
            " VALUES (?, ?, ?, ?)",
            [(entry_id, ref.kind.value, ref.subject_id, ref.label) for ref in refs],
        )
        self._conn.commit()

    def list_links_from(self, entry_id: str) -> list[SubjectRef]:
        cursor = self._conn.execute(
            "SELECT subject_kind, subject_id, label FROM log_links WHERE entry_id = ?"
            " ORDER BY rowid",
            (entry_id,),
        )
        return [
            SubjectRef(kind=SubjectKind(kind), subject_id=subject_id, label=label)
            for kind, subject_id, label in cursor.fetchall()
        ]

    def list_entries_linked_to(self, ref: SubjectRef) -> list[str]:
        cursor = self._conn.execute(
            "SELECT entry_id FROM log_links WHERE subject_kind = ? AND subject_id = ?"
            " ORDER BY rowid",
            ref.key(),
        )
        return [row[0] for row in cursor.fetchall()]

    def save_subject_objective(self, objective: SubjectObjective) -> None:
        self._conn.execute(
            "INSERT INTO subject_objectives"
            " (objective_id, subject_kind, subject_id, payload, updated_at)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(subject_kind, subject_id) DO UPDATE SET"
            " payload = excluded.payload, updated_at = excluded.updated_at",
            (
                objective.objective_id,
                objective.subject.kind.value,
                objective.subject.subject_id,
                objective.model_dump_json(),
                objective.updated_at.isoformat(),
            ),
        )
        self._conn.commit()

    def get_subject_objective(self, ref: SubjectRef) -> SubjectObjective | None:
        row = self._conn.execute(
            "SELECT payload FROM subject_objectives WHERE subject_kind = ? AND subject_id = ?",
            ref.key(),
        ).fetchone()
        return SubjectObjective.model_validate_json(row[0]) if row else None

    def add_content_target(self, content_id: str, target: SubjectRef) -> bool:
        """Aim a content piece at a subject; False when it already was."""
        cursor = self._conn.execute(
            "INSERT OR IGNORE INTO content_targets"
            " (content_id, target_kind, target_id, label, added_at) VALUES (?, ?, ?, ?, ?)",
            (
                content_id,
                target.kind.value,
                target.subject_id,
                target.label,
                datetime.now(UTC).isoformat(),
            ),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def remove_content_target(self, content_id: str, target: SubjectRef) -> bool:
        cursor = self._conn.execute(
            "DELETE FROM content_targets WHERE content_id = ? AND target_kind = ? AND target_id = ?",
            (content_id, *target.key()),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def list_content_targets(self, content_id: str) -> list[SubjectRef]:
        cursor = self._conn.execute(
            "SELECT target_kind, target_id, label FROM content_targets WHERE content_id = ?"
            " ORDER BY added_at, rowid",
            (content_id,),
        )
        return [
            SubjectRef(kind=SubjectKind(kind), subject_id=target_id, label=label)
            for kind, target_id, label in cursor.fetchall()
        ]

    def list_content_aimed_at(self, target: SubjectRef) -> list[str]:
        """Content ids aimed at this subject, oldest link first."""
        cursor = self._conn.execute(
            "SELECT content_id FROM content_targets WHERE target_kind = ? AND target_id = ?"
            " ORDER BY added_at, rowid",
            target.key(),
        )
        return [row[0] for row in cursor.fetchall()]

    def move_company_subject_refs(self, old_key: str, new_key: str, new_label: str) -> int:
        """Re-key every RFC-089 reference to a company on rename: its subject
        timeline, its objective, log links pointing at it and content aimed
        at it — columns and serialized payload subject ids alike, or the old
        name keeps a readable timeline and the new one starts empty.

        A link or target that already points at the new key is the same
        reference, so the duplicate is dropped. Two objectives are not the
        same reference: if both keys have one, ValueError is raised before
        anything moves rather than silently losing either. Returns the
        number of references moved."""
        old_ref = SubjectRef(kind=SubjectKind.COMPANY, subject_id=old_key, label=new_label)
        new_ref = SubjectRef(kind=SubjectKind.COMPANY, subject_id=new_key, label=new_label)
        objective = self.get_subject_objective(old_ref)
        if objective is not None and self.get_subject_objective(new_ref) is not None:
            raise ValueError(
                f"both {old_key!r} and {new_key!r} have a subject objective; "
                "resolve one before renaming"
            )
        moved = 0
        for entry_id, payload in self._conn.execute(
            "SELECT entry_id, payload FROM subject_log"
            " WHERE subject_kind = 'company' AND subject_id = ?",
            (old_key,),
        ).fetchall():
            entry = SubjectLogEntry.model_validate_json(payload)
            renamed = entry.model_copy(update={"subject": new_ref})
            self._conn.execute(
                "UPDATE subject_log SET subject_id = ?, payload = ? WHERE entry_id = ?",
                (new_key, renamed.model_dump_json(), entry_id),
            )
            moved += 1
        if objective is not None:
            renamed_objective = objective.model_copy(update={"subject": new_ref})
            self._conn.execute(
                "UPDATE subject_objectives SET subject_id = ?, payload = ?"
                " WHERE subject_kind = 'company' AND subject_id = ?",
                (new_key, renamed_objective.model_dump_json(), old_key),
            )
            moved += 1
        for table, kind_col, id_col in (
            ("log_links", "subject_kind", "subject_id"),
            ("content_targets", "target_kind", "target_id"),
        ):
            # OR IGNORE: a row already pointing at the new key stays; the
            # duplicate under the old key is then dropped.
            cursor = self._conn.execute(
                f"UPDATE OR IGNORE {table} SET {id_col} = ?, label = ?"  # noqa: S608
                f" WHERE {kind_col} = 'company' AND {id_col} = ?",
                (new_key, new_label, old_key),
            )
            moved += cursor.rowcount
            self._conn.execute(
                f"DELETE FROM {table} WHERE {kind_col} = 'company' AND {id_col} = ?",  # noqa: S608
                (old_key,),
            )
        self._conn.commit()
        return moved

    def delete_company_subject_refs(self, key: str) -> bool:
        """Remove every RFC-089 reference to a company on delete: its subject
        timeline (and links from those entries), its objective, log links
        pointing at it and content aimed at it. Entries logged against
        other subjects survive; only their link to this company goes.
        Returns whether anything was removed."""
        removed = False
        statements = (
            (
                "DELETE FROM log_links WHERE entry_id IN"
                " (SELECT entry_id FROM subject_log"
                " WHERE subject_kind = 'company' AND subject_id = ?)"
            ),
            "DELETE FROM subject_log WHERE subject_kind = 'company' AND subject_id = ?",
            "DELETE FROM subject_objectives WHERE subject_kind = 'company' AND subject_id = ?",
            "DELETE FROM log_links WHERE subject_kind = 'company' AND subject_id = ?",
            "DELETE FROM content_targets WHERE target_kind = 'company' AND target_id = ?",
        )
        for statement in statements:
            cursor = self._conn.execute(statement, (key,))
            removed = removed or cursor.rowcount > 0
        self._conn.commit()
        return removed

    def get_subject(self, subject_id: str) -> Subject | None:
        row = self._conn.execute(
            "SELECT payload FROM subjects WHERE subject_id = ?", (subject_id,)
        ).fetchone()
        return Subject.model_validate_json(row[0]) if row else None

    def add_corpus_document(self, document: CorpusDocument, body: str) -> None:
        try:
            self._conn.execute(
                "INSERT INTO corpus_documents (doc_id, source_record_id, payload, created_at)"
                " VALUES (?, ?, ?, ?)",
                (
                    document.doc_id,
                    document.source_record_id,
                    document.model_dump_json(),
                    document.added_at.isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(
                f"corpus document for source {document.source_record_id} already exists"
            ) from exc
        self._conn.execute(
            "INSERT INTO corpus_fts (doc_id, title, body) VALUES (?, ?, ?)",
            (document.doc_id, document.title, body),
        )
        self._mark_changed("corpus", document.doc_id)
        self._conn.commit()

    def find_corpus_document_by_source(self, source_record_id: str) -> CorpusDocument | None:
        cursor = self._conn.execute(
            "SELECT payload FROM corpus_documents WHERE source_record_id = ?",
            (source_record_id,),
        )
        row: tuple[str] | None = cursor.fetchone()
        return CorpusDocument.model_validate_json(row[0]) if row else None

    def list_corpus_documents(self) -> list[CorpusDocument]:
        cursor = self._conn.execute(
            "SELECT payload FROM corpus_documents ORDER BY created_at, doc_id"
        )
        return [CorpusDocument.model_validate_json(row[0]) for row in cursor.fetchall()]

    def count_corpus_documents(self) -> int:
        cursor = self._conn.execute("SELECT COUNT(*) FROM corpus_documents")
        count: int = cursor.fetchone()[0]
        return count

    def add_person(self, person: Person) -> None:
        try:
            self._conn.execute(
                "INSERT INTO people (person_id, name_key, payload, created_at) VALUES (?, ?, ?, ?)",
                (
                    person.person_id,
                    person.name_key,
                    person.model_dump_json(),
                    person.created_at.isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(f"a person named {person.name!r} already exists") from exc
        self._mark_changed("person", person.person_id)
        self._conn.commit()

    def update_person(self, person: Person) -> None:
        cursor = self._conn.execute(
            # A row kept apart by #635's migration ('<key> #<id>') keeps its
            # distinct key while its name still folds to the shared one.
            "UPDATE people SET name_key = CASE WHEN name_key = ? || ' #' || substr(person_id, 1, 8)"
            " THEN name_key ELSE ? END, payload = ? WHERE person_id = ?",
            (person.name_key, person.name_key, person.model_dump_json(), person.person_id),
        )
        if cursor.rowcount == 0:
            raise KeyError(f"person {person.person_id} does not exist")
        self._mark_changed("person", person.person_id)
        self._conn.commit()

    def find_person_by_name_key(self, key: str) -> Person | None:
        # Normalized here too (#635), so a caller holding an old-style key
        # still finds the row.
        cursor = self._conn.execute(
            "SELECT payload FROM people WHERE name_key = ?", (name_key(key),)
        )
        row: tuple[str] | None = cursor.fetchone()
        return Person.model_validate_json(row[0]) if row else None

    def get_person(self, person_id: str) -> Person | None:
        cursor = self._conn.execute("SELECT payload FROM people WHERE person_id = ?", (person_id,))
        row: tuple[str] | None = cursor.fetchone()
        return Person.model_validate_json(row[0]) if row else None

    def list_people(self) -> list[Person]:
        cursor = self._conn.execute("SELECT payload FROM people ORDER BY name_key")
        return [Person.model_validate_json(row[0]) for row in cursor.fetchall()]

    def count_people(self) -> int:
        cursor = self._conn.execute("SELECT COUNT(*) FROM people")
        count: int = cursor.fetchone()[0]
        return count

    def rename_person(self, person_id: str, new_name: str) -> Person:
        """Rename in place — person_id and every person_id-keyed record are untouched.

        Raises DuplicateRecordError if new_name already belongs to a different person.
        """
        person = self.get_person(person_id)
        if person is None:
            raise KeyError(f"person {person_id} does not exist")
        new_key = name_key(new_name)
        existing = self.find_person_by_name_key(new_key)
        if existing is not None and existing.person_id != person_id:
            raise DuplicateRecordError(f"a person named {new_name!r} already exists")
        old_name = person.name
        renamed = person.model_copy(update={"name": new_name.strip()})
        self.update_person(renamed)
        self.watchlist_rename_member("person", old_name, renamed.name)
        return renamed

    def delete_person(self, person_id: str) -> bool:
        """Delete a person and everything keyed to them: documents (+FTS+embeddings),
        POV card, deep-dive dossier, news, outreach brief, relationship
        objective/log, and any watchlist membership."""
        person = self.get_person(person_id)
        if person is None:
            return False
        for doc in self.list_external_documents(person_id):
            self._conn.execute("DELETE FROM external_documents WHERE doc_id = ?", (doc.doc_id,))
            self._conn.execute("DELETE FROM external_fts WHERE doc_id = ?", (doc.doc_id,))
            self._conn.execute("DELETE FROM embeddings WHERE doc_id = ?", (doc.doc_id,))
        self._conn.execute("DELETE FROM pov_cards WHERE person_id = ?", (person_id,))
        self._conn.execute("DELETE FROM person_dossiers WHERE person_id = ?", (person_id,))
        self._conn.execute("DELETE FROM news_items WHERE person_id = ?", (person_id,))
        self._conn.execute("DELETE FROM news_seen WHERE person_id = ?", (person_id,))
        self._conn.execute("DELETE FROM outreach_briefs WHERE person_id = ?", (person_id,))
        self._conn.execute("DELETE FROM relationship_objectives WHERE person_id = ?", (person_id,))
        self._conn.execute(
            "DELETE FROM log_links WHERE entry_id IN"
            " (SELECT entry_id FROM relationship_log WHERE person_id = ?)",
            (person_id,),
        )
        self._conn.execute("DELETE FROM relationship_log WHERE person_id = ?", (person_id,))
        for table, kind_col, id_col in (
            ("log_links", "subject_kind", "subject_id"),
            ("content_targets", "target_kind", "target_id"),
        ):
            self._conn.execute(
                f"DELETE FROM {table} WHERE {kind_col} = 'person' AND {id_col} = ?",  # noqa: S608
                (person_id,),
            )
        self._conn.execute("DELETE FROM people WHERE person_id = ?", (person_id,))
        self._mark_changed("person", person_id)
        self._conn.commit()
        self.watchlist_delete_member("person", person.name)
        return True

    def save_digest_action(self, key: str, payload: str) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO digest_actions (action_key, payload) VALUES (?, ?)",
            (key, payload),
        )
        self._conn.commit()

    def get_digest_action(self, key: str) -> str | None:
        row = self._conn.execute(
            "SELECT payload FROM digest_actions WHERE action_key = ?", (key,)
        ).fetchone()
        return str(row[0]) if row else None

    def set_action_verdict(self, action_key: str, verdict: str, until: str | None = None) -> None:
        """Record a triage verdict for a digest action key (RFC-031)."""
        self._conn.execute(
            "INSERT OR REPLACE INTO action_verdicts (action_key, verdict, until, noted_at)"
            " VALUES (?, ?, ?, ?)",
            (action_key, verdict, until, datetime.now(UTC).isoformat()),
        )
        self._mark_changed("verdict", action_key)
        self._conn.commit()

    def clear_action_verdict(self, action_key: str) -> bool:
        cursor = self._conn.execute(
            "DELETE FROM action_verdicts WHERE action_key = ?", (action_key,)
        )
        if cursor.rowcount:
            self._mark_changed("verdict", action_key)
        self._conn.commit()
        return cursor.rowcount > 0

    def list_action_verdicts(self) -> list[dict[str, str | None]]:
        cursor = self._conn.execute(
            "SELECT action_key, verdict, until, noted_at FROM action_verdicts ORDER BY noted_at"
        )
        return [
            {"action_key": row[0], "verdict": row[1], "until": row[2], "noted_at": row[3]}
            for row in cursor.fetchall()
        ]

    def save_answer(self, record: AnswerRecord) -> None:
        """Insert or replace one answer-bank record and resync its FTS row (RFC-030)."""
        self._conn.execute(
            "INSERT OR REPLACE INTO answers (answer_id, payload, created_at) VALUES (?, ?, ?)",
            (record.answer_id, record.model_dump_json(), record.created_at.isoformat()),
        )
        self._conn.execute("DELETE FROM answers_fts WHERE answer_id = ?", (record.answer_id,))
        self._conn.execute(
            "INSERT INTO answers_fts (answer_id, question, answer) VALUES (?, ?, ?)",
            (record.answer_id, record.question, record.answer),
        )
        self._conn.commit()

    def get_answer(self, answer_id: str) -> AnswerRecord | None:
        cursor = self._conn.execute("SELECT payload FROM answers WHERE answer_id = ?", (answer_id,))
        row: tuple[str] | None = cursor.fetchone()
        return AnswerRecord.model_validate_json(row[0]) if row else None

    def list_answers(self) -> list[AnswerRecord]:
        cursor = self._conn.execute("SELECT payload FROM answers ORDER BY created_at, answer_id")
        return [AnswerRecord.model_validate_json(row[0]) for row in cursor.fetchall()]

    def delete_answer(self, answer_id: str) -> bool:
        cursor = self._conn.execute("DELETE FROM answers WHERE answer_id = ?", (answer_id,))
        self._conn.execute("DELETE FROM answers_fts WHERE answer_id = ?", (answer_id,))
        self._conn.commit()
        return cursor.rowcount > 0

    def search_answers(self, query: str, limit: int = 5) -> list[tuple[AnswerRecord, str]]:
        """Full-text search over questions and answers; (record, snippet) by relevance."""
        try:
            cursor = self._conn.execute(
                "SELECT a.payload, snippet(answers_fts, 1, '[', ']', ' … ', 16)"
                " FROM answers_fts JOIN answers a ON a.answer_id = answers_fts.answer_id"
                " WHERE answers_fts MATCH ? ORDER BY rank LIMIT ?",
                (query, limit),
            )
            rows: list[tuple[str, str]] = cursor.fetchall()
        except sqlite3.OperationalError as exc:
            raise CorpusSearchError(
                f"search query {query!r} could not be parsed ({exc}). "
                "Use plain words, quoted phrases, or AND/OR/NOT."
            ) from exc
        return [(AnswerRecord.model_validate_json(payload), snippet) for payload, snippet in rows]

    def _drop_seen_news(self, person_id: str) -> None:
        """Keep the snapshot clear of acknowledged items after records combine."""
        self._conn.execute(
            "DELETE FROM news_items WHERE person_id = ? AND json_extract(payload, '$.url') IN"
            " (SELECT url FROM news_seen WHERE person_id = ?)",
            (person_id, person_id),
        )

    def move_person_content(self, old_person_id: str, new_person_id: str) -> None:
        """Reassign documents and news to a new person id (RFC-029 anchor re-key)."""
        self._conn.execute(
            "UPDATE external_documents SET person_id = ? WHERE person_id = ?",
            (new_person_id, old_person_id),
        )
        self._conn.execute(
            "UPDATE news_items SET person_id = ? WHERE person_id = ?",
            (new_person_id, old_person_id),
        )
        self._conn.execute(
            "UPDATE OR IGNORE news_seen SET person_id = ? WHERE person_id = ?",
            (new_person_id, old_person_id),
        )
        self._conn.execute("DELETE FROM news_seen WHERE person_id = ?", (old_person_id,))
        self._drop_seen_news(new_person_id)
        self._conn.commit()

    def merge_person(self, keep_id: str, absorb_id: str) -> Person:
        """Merge absorb_id into keep_id: keep_id's blank fields are filled from absorb_id,
        absorb_id's documents/news reassign to keep_id, its POV card and outreach brief move
        over only if keep_id doesn't already have one, then absorb_id is deleted."""
        keep = self.get_person(keep_id)
        absorb = self.get_person(absorb_id)
        if keep is None or absorb is None:
            raise KeyError("both people must exist to merge")
        if keep_id == absorb_id:
            raise ValueError("cannot merge a person into themself")
        filled = {
            field: getattr(absorb, field)
            for field in ("company", "position", "linkedin_url", "email", "substack_url")
            if not getattr(keep, field) and getattr(absorb, field)
        }
        # The verified-connection signal survives the merge regardless of which
        # record is kept: origin and connected_on feed the warmth score (#65).
        if (
            absorb.origin is PersonOrigin.LINKEDIN_CONNECTIONS
            and keep.origin is not PersonOrigin.LINKEDIN_CONNECTIONS
        ):
            filled["origin"] = absorb.origin
        if not keep.connected_on and absorb.connected_on:
            filled["connected_on"] = absorb.connected_on
        filled["connection_fields"] = {**absorb.connection_fields, **keep.connection_fields}
        filled["connection_imports"] = keep.connection_imports + [
            item for item in absorb.connection_imports if item not in keep.connection_imports
        ]
        merged = keep.model_copy(update=filled) if filled else keep
        if filled:
            self.update_person(merged)
        self._conn.execute(
            "UPDATE external_documents SET person_id = ? WHERE person_id = ?",
            (keep_id, absorb_id),
        )
        self._conn.execute(
            "UPDATE news_items SET person_id = ? WHERE person_id = ?", (keep_id, absorb_id)
        )
        self._conn.execute(
            "UPDATE OR IGNORE news_seen SET person_id = ? WHERE person_id = ?", (keep_id, absorb_id)
        )
        self._conn.execute("DELETE FROM news_seen WHERE person_id = ?", (absorb_id,))
        self._drop_seen_news(keep_id)
        if self.get_pov_card(keep_id) is None:
            self._conn.execute(
                "UPDATE pov_cards SET person_id = ? WHERE person_id = ?", (keep_id, absorb_id)
            )
        else:
            self._conn.execute("DELETE FROM pov_cards WHERE person_id = ?", (absorb_id,))
        if self.get_person_dossier(keep_id) is None:
            self._conn.execute(
                "UPDATE person_dossiers SET person_id = ? WHERE person_id = ?",
                (keep_id, absorb_id),
            )
        else:
            self._conn.execute("DELETE FROM person_dossiers WHERE person_id = ?", (absorb_id,))
        if self.get_outreach_brief(keep_id) is None:
            self._conn.execute(
                "UPDATE outreach_briefs SET person_id = ? WHERE person_id = ?",
                (keep_id, absorb_id),
            )
        else:
            self._conn.execute("DELETE FROM outreach_briefs WHERE person_id = ?", (absorb_id,))
        if self.get_objective(keep_id) is None:
            self._conn.execute(
                "UPDATE relationship_objectives SET person_id = ? WHERE person_id = ?",
                (keep_id, absorb_id),
            )
        else:
            self._conn.execute(
                "DELETE FROM relationship_objectives WHERE person_id = ?", (absorb_id,)
            )
        self._conn.execute(
            "UPDATE relationship_log SET person_id = ? WHERE person_id = ?", (keep_id, absorb_id)
        )
        for table, kind_col, id_col in (
            ("log_links", "subject_kind", "subject_id"),
            ("content_targets", "target_kind", "target_id"),
        ):
            # OR IGNORE: a row already pointing at the kept person stays; the
            # absorbed duplicate is then dropped.
            self._conn.execute(
                f"UPDATE OR IGNORE {table} SET {id_col} = ?, label = ?"  # noqa: S608
                f" WHERE {kind_col} = 'person' AND {id_col} = ?",
                (keep_id, keep.name, absorb_id),
            )
            self._conn.execute(
                f"DELETE FROM {table} WHERE {kind_col} = 'person' AND {id_col} = ?",  # noqa: S608
                (absorb_id,),
            )
        self._conn.execute("DELETE FROM people WHERE person_id = ?", (absorb_id,))
        self._mark_changed("person", absorb_id)
        self._mark_changed("person", keep_id)
        self._conn.commit()
        self.watchlist_delete_member("person", absorb.name)
        return merged

    def add_external_document(self, document: ExternalDocument, body: str) -> None:
        try:
            self._conn.execute(
                "INSERT INTO external_documents"
                " (doc_id, source_record_id, person_id, payload, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    document.doc_id,
                    document.source_record_id,
                    document.person_id,
                    document.model_dump_json(),
                    document.added_at.isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(
                f"external document for source {document.source_record_id} already exists"
            ) from exc
        self._conn.execute(
            "INSERT INTO external_fts (doc_id, title, body) VALUES (?, ?, ?)",
            (document.doc_id, document.title, body),
        )
        self._conn.commit()

    def delete_external_documents_for_records(self, source_record_ids: Iterable[str]) -> int:
        """Drop the documents derived from these source records; return how many.

        The records themselves stay — they are insert-only provenance. This is
        the document-side of RFC-028 lineage: when a newer version of the same
        document arrives, the older version's derived document is replaced
        rather than left in the pool to be quoted alongside its own successor.
        """
        removed = 0
        for record_id in source_record_ids:
            document = self.find_external_document_by_source(record_id)
            if document is None:
                continue
            self._conn.execute(
                "DELETE FROM external_documents WHERE doc_id = ?", (document.doc_id,)
            )
            self._conn.execute("DELETE FROM external_fts WHERE doc_id = ?", (document.doc_id,))
            self._conn.execute("DELETE FROM embeddings WHERE doc_id = ?", (document.doc_id,))
            removed += 1
        self._conn.commit()
        return removed

    def find_external_document_by_source(self, source_record_id: str) -> ExternalDocument | None:
        cursor = self._conn.execute(
            "SELECT payload FROM external_documents WHERE source_record_id = ?",
            (source_record_id,),
        )
        row: tuple[str] | None = cursor.fetchone()
        return ExternalDocument.model_validate_json(row[0]) if row else None

    def list_external_documents(self, person_id: str | None = None) -> list[ExternalDocument]:
        if person_id is None:
            cursor = self._conn.execute(
                "SELECT payload FROM external_documents ORDER BY created_at, doc_id"
            )
        else:
            cursor = self._conn.execute(
                "SELECT payload FROM external_documents WHERE person_id = ?"
                " ORDER BY created_at, doc_id",
                (person_id,),
            )
        return [ExternalDocument.model_validate_json(row[0]) for row in cursor.fetchall()]

    def save_pov_card(self, card: PovCard) -> None:
        """Insert or replace the card for its person (cards are rebuilt, not versioned)."""
        self._conn.execute(
            "INSERT INTO pov_cards (card_id, person_id, payload, created_at)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(person_id) DO UPDATE SET card_id = excluded.card_id,"
            " payload = excluded.payload, created_at = excluded.created_at",
            (
                card.card_id,
                card.person_id,
                card.model_dump_json(),
                card.generated_at.isoformat(),
            ),
        )
        self._conn.commit()

    def get_pov_card(self, person_id: str) -> PovCard | None:
        cursor = self._conn.execute(
            "SELECT payload FROM pov_cards WHERE person_id = ?", (person_id,)
        )
        row: tuple[str] | None = cursor.fetchone()
        return PovCard.model_validate_json(row[0]) if row else None

    def list_pov_cards(self) -> list[PovCard]:
        cursor = self._conn.execute("SELECT payload FROM pov_cards ORDER BY created_at")
        return [PovCard.model_validate_json(row[0]) for row in cursor.fetchall()]

    def save_value_profile(self, profile: ValueProfile) -> None:
        """Insert or replace the profile for its (subject, view) (rebuilt,
        not versioned — same lifecycle as save_pov_card).

        The view is a column as well as a payload field (#356) so the
        database enforces one profile per reading. Keyed on subject_id
        alone, a work-view rebuild would replace the character profile —
        the two readings of the same captures deleting each other."""
        self._conn.execute(
            "INSERT INTO value_profiles"
            " (profile_id, subject_id, profile_view, payload, created_at)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(subject_id, profile_view) DO UPDATE SET"
            " profile_id = excluded.profile_id,"
            " payload = excluded.payload, created_at = excluded.created_at",
            (
                profile.profile_id,
                profile.subject_id,
                profile.view.value,
                profile.model_dump_json(),
                profile.generated_at.isoformat(),
            ),
        )
        self._conn.commit()

    def get_value_profile(
        self, subject_id: str, view: ValueView = ValueView.CHARACTER
    ) -> ValueProfile | None:
        """The stored profile for one subject and reading. The default keeps
        every caller that predates views asking the question it asked."""
        cursor = self._conn.execute(
            "SELECT payload FROM value_profiles WHERE subject_id = ? AND profile_view = ?",
            (subject_id, view.value),
        )
        row: tuple[str] | None = cursor.fetchone()
        return ValueProfile.model_validate_json(row[0]) if row else None

    def save_person_dossier(self, dossier: PersonDossier) -> None:
        """Insert or replace the dossier for its person (rebuilt, not versioned — #222)."""
        self._conn.execute(
            "INSERT INTO person_dossiers (dossier_id, person_id, payload, created_at)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(person_id) DO UPDATE SET dossier_id = excluded.dossier_id,"
            " payload = excluded.payload, created_at = excluded.created_at",
            (
                dossier.dossier_id,
                dossier.person_id,
                dossier.model_dump_json(),
                dossier.generated_at.isoformat(),
            ),
        )
        self._conn.commit()

    def get_person_dossier(self, person_id: str) -> PersonDossier | None:
        cursor = self._conn.execute(
            "SELECT payload FROM person_dossiers WHERE person_id = ?", (person_id,)
        )
        row: tuple[str] | None = cursor.fetchone()
        return PersonDossier.model_validate_json(row[0]) if row else None

    def person_dossier_ids(self) -> set[str]:
        """Every person_id with a saved dossier, in one query (no payloads)."""
        cursor = self._conn.execute("SELECT person_id FROM person_dossiers")
        return {row[0] for row in cursor.fetchall()}

    def save_company_dossier(self, dossier: CompanyDossier) -> None:
        """Insert or replace a company's deep dive (rebuilt, not versioned — #350)."""
        self._conn.execute(
            "INSERT INTO company_dossiers (dossier_id, company_key, payload, created_at)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(company_key) DO UPDATE SET dossier_id = excluded.dossier_id,"
            " payload = excluded.payload, created_at = excluded.created_at",
            (
                dossier.dossier_id,
                dossier.company_key,
                dossier.model_dump_json(),
                dossier.generated_at.isoformat(),
            ),
        )
        self._conn.commit()

    def get_company_dossier(self, company_key: str) -> CompanyDossier | None:
        cursor = self._conn.execute(
            "SELECT payload FROM company_dossiers WHERE company_key = ?", (company_key,)
        )
        row: tuple[str] | None = cursor.fetchone()
        return CompanyDossier.model_validate_json(row[0]) if row else None

    def delete_company_dossier(self, company_key: str) -> bool:
        cursor = self._conn.execute(
            "DELETE FROM company_dossiers WHERE company_key = ?", (company_key,)
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def move_company_dossier(self, old_key: str, new_key: str, new_name: str) -> bool:
        """Re-key a stored deep dive on rename. A dossier already present under
        new_key wins; the old one is dropped rather than overwriting it (the
        same rule move_pov_card follows)."""
        dossier = self.get_company_dossier(old_key)
        if dossier is None:
            return False
        self.delete_company_dossier(old_key)
        if self.get_company_dossier(new_key) is None:
            self.save_company_dossier(
                dossier.model_copy(update={"company_key": new_key, "company_name": new_name})
            )
        return True

    def save_objective(self, objective: RelationshipObjective) -> None:
        """Insert or replace the objective for its person (RFC-037: revised, not versioned)."""
        self._conn.execute(
            "INSERT INTO relationship_objectives"
            " (objective_id, person_id, payload, updated_at)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(person_id) DO UPDATE SET objective_id = excluded.objective_id,"
            " payload = excluded.payload, updated_at = excluded.updated_at",
            (
                objective.objective_id,
                objective.person_id,
                objective.model_dump_json(),
                objective.updated_at.isoformat(),
            ),
        )
        self._conn.commit()

    def get_objective(self, person_id: str) -> RelationshipObjective | None:
        cursor = self._conn.execute(
            "SELECT payload FROM relationship_objectives WHERE person_id = ?", (person_id,)
        )
        row: tuple[str] | None = cursor.fetchone()
        return RelationshipObjective.model_validate_json(row[0]) if row else None

    def list_objectives(self) -> list[RelationshipObjective]:
        """Every objective, owned by its relational person_id: a merge moves the
        column, not the serialized payload, so the column is the truth."""
        cursor = self._conn.execute(
            "SELECT person_id, payload FROM relationship_objectives ORDER BY updated_at"
        )
        return [
            RelationshipObjective.model_validate_json(payload).model_copy(
                update={"person_id": person_id}
            )
            for person_id, payload in cursor.fetchall()
        ]

    def delete_objective(self, person_id: str) -> bool:
        cursor = self._conn.execute(
            "DELETE FROM relationship_objectives WHERE person_id = ?", (person_id,)
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def add_log_entry(self, entry: RelationshipLogEntry) -> None:
        try:
            self._conn.execute(
                "INSERT INTO relationship_log"
                " (entry_id, person_id, source_record_id, payload, happened_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    entry.entry_id,
                    entry.person_id,
                    entry.source_record_id,
                    entry.model_dump_json(),
                    entry.happened_at.isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(
                f"log entry for source {entry.source_record_id} already exists"
            ) from exc
        self._conn.commit()

    def find_transcript_filing(
        self, person_id: str, content_hash: str
    ) -> RelationshipLogEntry | None:
        """Find a completed endorsement of these original bytes for this person.

        Join original provenance, rather than the synthesized note's hash: two
        transcripts can compose identical notes, and a renamed upload is the
        same filing. Existing filings are covered without a schema migration.
        """
        row = self._conn.execute(
            "SELECT log.person_id, log.payload FROM relationship_log AS log"
            " JOIN source_records AS original"
            " ON original.source_locator = json_extract(log.payload, '$.source_url')"
            " WHERE log.person_id = ? AND original.content_hash = ?"
            " AND original.source_type = 'transcript'"
            " AND json_extract(log.payload, '$.evidence_tier') = 'endorsed'"
            " ORDER BY log.happened_at LIMIT 1",
            (person_id, content_hash),
        ).fetchone()
        return self._log_entry(row[0], row[1]) if row else None

    def mark_commitment_done(self, item_key: str, when: datetime) -> None:
        """Record that a commitment is done (#435); marking twice keeps the first time."""
        self._conn.execute(
            "INSERT OR IGNORE INTO commitments_done (item_key, done_at) VALUES (?, ?)",
            (item_key, when.isoformat()),
        )
        self._conn.commit()

    def done_commitment_keys(self) -> set[str]:
        return {row[0] for row in self._conn.execute("SELECT item_key FROM commitments_done")}

    def list_log_entries(self, person_id: str | None = None) -> list[RelationshipLogEntry]:
        if person_id is None:
            cursor = self._conn.execute(
                "SELECT person_id, payload FROM relationship_log ORDER BY happened_at, entry_id"
            )
        else:
            cursor = self._conn.execute(
                "SELECT person_id, payload FROM relationship_log WHERE person_id = ?"
                " ORDER BY happened_at, entry_id",
                (person_id,),
            )
        return [self._log_entry(row[0], row[1]) for row in cursor.fetchall()]

    def list_news_items(self) -> list[NewsItem]:
        cursor = self._conn.execute("SELECT payload FROM news_items ORDER BY fetched_at, item_id")
        return [NewsItem.model_validate_json(row[0]) for row in cursor.fetchall()]

    def list_research_snapshots(self) -> list[ResearchSnapshot]:
        cursor = self._conn.execute(
            "SELECT payload FROM research_snapshots ORDER BY fetched_at, url"
        )
        return [ResearchSnapshot.model_validate_json(row[0]) for row in cursor.fetchall()]

    def list_outreach_briefs(self) -> list[OutreachBrief]:
        cursor = self._conn.execute("SELECT payload FROM outreach_briefs ORDER BY created_at")
        return [OutreachBrief.model_validate_json(row[0]) for row in cursor.fetchall()]

    def watchlist_add(self, list_name: str, member_kind: str, member_name: str) -> bool:
        """Add a member to a (implicitly created) watchlist; False if already there."""
        list_key = " ".join(list_name.lower().split())
        try:
            self._conn.execute(
                "INSERT INTO watchlist_members"
                " (list_key, list_name, member_kind, member_name, added_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    list_key,
                    list_name.strip(),
                    member_kind,
                    member_name.strip(),
                    datetime.now(UTC).isoformat(),
                ),
            )
        except sqlite3.IntegrityError:
            return False
        self._conn.commit()
        return True

    def watchlist_remove(self, list_name: str, member_kind: str, member_name: str) -> bool:
        list_key = " ".join(list_name.lower().split())
        cursor = self._conn.execute(
            "DELETE FROM watchlist_members"
            " WHERE list_key = ? AND member_kind = ? AND member_name = ?",
            (list_key, member_kind, member_name.strip()),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def watchlists(self) -> list[tuple[str, int]]:
        """All watchlists with member counts, by name."""
        cursor = self._conn.execute(
            "SELECT MIN(list_name), COUNT(*) FROM watchlist_members"
            " GROUP BY list_key ORDER BY list_key"
        )
        return [(row[0], row[1]) for row in cursor.fetchall()]

    def watchlist_members(self, list_name: str) -> list[tuple[str, str]]:
        """(member_kind, member_name) rows for one list, in added order."""
        list_key = " ".join(list_name.lower().split())
        cursor = self._conn.execute(
            "SELECT member_kind, member_name FROM watchlist_members"
            " WHERE list_key = ? ORDER BY added_at, member_name",
            (list_key,),
        )
        return [(row[0], row[1]) for row in cursor.fetchall()]

    def all_watchlist_members(self) -> list[tuple[str, str]]:
        """(member_kind, member_name) for every member of every list, in one query."""
        cursor = self._conn.execute(
            "SELECT DISTINCT member_kind, member_name FROM watchlist_members"
        )
        return [(row[0], row[1]) for row in cursor.fetchall()]

    def migration_done(self, name: str) -> bool:
        self._conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)")
        row = self._conn.execute(
            "SELECT 1 FROM schema_migrations WHERE name = ?", (name,)
        ).fetchone()
        return row is not None

    def backfill_watchlist_once(
        self, migration: str, list_name: str, member_kind: str, names: list[str]
    ) -> int | None:
        """Add names to a list exactly once per workspace, ever.

        The marker and the members commit together, so a crash leaves neither,
        and a later run never re-adds someone the owner has since removed.
        Returns how many were added, or None if this migration already ran.
        """
        self._conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)")
        inserted = self._conn.execute(
            "INSERT OR IGNORE INTO schema_migrations (name) VALUES (?)", (migration,)
        )
        if not inserted.rowcount:
            self._conn.commit()
            return None
        list_key = " ".join(list_name.lower().split())
        now = datetime.now(UTC).isoformat()
        added = 0
        for name in names:
            cursor = self._conn.execute(
                "INSERT OR IGNORE INTO watchlist_members"
                " (list_key, list_name, member_kind, member_name, added_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (list_key, list_name.strip(), member_kind, name.strip(), now),
            )
            added += cursor.rowcount
        self._conn.commit()
        return added

    def watchlist_rename_member(self, member_kind: str, old_name: str, new_name: str) -> int:
        """Rename a member across every list it's on; returns the number of lists touched."""
        cursor = self._conn.execute(
            "UPDATE watchlist_members SET member_name = ?"
            " WHERE member_kind = ? AND member_name = ?",
            (new_name, member_kind, old_name),
        )
        self._conn.commit()
        return cursor.rowcount

    def watchlist_delete_member(self, member_kind: str, name: str) -> int:
        """Remove a member from every list it's on; returns the number of lists touched."""
        cursor = self._conn.execute(
            "DELETE FROM watchlist_members WHERE member_kind = ? AND member_name = ?",
            (member_kind, name),
        )
        self._conn.commit()
        return cursor.rowcount

    def replace_person_news(self, person_id: str, items: list[NewsItem]) -> None:
        """News is a refreshed snapshot, not an archive: old items are replaced."""
        self._conn.execute("DELETE FROM news_items WHERE person_id = ?", (person_id,))
        self._conn.executemany(
            "INSERT INTO news_items (item_id, person_id, payload, fetched_at) VALUES (?, ?, ?, ?)",
            [
                (item.item_id, item.person_id, item.model_dump_json(), item.fetched_at.isoformat())
                for item in items
            ],
        )
        self._conn.commit()

    def mark_news_seen(self, person_id: str, urls: list[str]) -> None:
        """Acknowledge news items so a later fetch never stores them again (#549)."""
        now = datetime.now(UTC).isoformat()
        self._conn.executemany(
            "INSERT OR IGNORE INTO news_seen (person_id, url, seen_at) VALUES (?, ?, ?)",
            [(person_id, url, now) for url in urls],
        )
        if urls:
            marks = ", ".join("?" for _ in urls)
            self._conn.execute(
                f"DELETE FROM news_items WHERE person_id = ? AND json_extract(payload, '$.url')"
                f" IN ({marks})",
                (person_id, *urls),
            )
        self._conn.commit()

    def seen_news_urls(self, person_id: str) -> set[str]:
        cursor = self._conn.execute("SELECT url FROM news_seen WHERE person_id = ?", (person_id,))
        return {row[0] for row in cursor.fetchall()}

    def list_person_news(self, person_id: str) -> list[NewsItem]:
        cursor = self._conn.execute(
            "SELECT payload FROM news_items WHERE person_id = ? ORDER BY fetched_at, item_id",
            (person_id,),
        )
        return [NewsItem.model_validate_json(row[0]) for row in cursor.fetchall()]

    def save_outreach_brief(self, brief: OutreachBrief) -> None:
        """Insert or replace the brief for its person (briefs are rebuilt, not versioned)."""
        self._conn.execute(
            "INSERT INTO outreach_briefs (brief_id, person_id, payload, created_at)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(person_id) DO UPDATE SET brief_id = excluded.brief_id,"
            " payload = excluded.payload, created_at = excluded.created_at",
            (
                brief.brief_id,
                brief.person_id,
                brief.model_dump_json(),
                brief.generated_at.isoformat(),
            ),
        )
        self._conn.commit()

    def get_outreach_brief(self, person_id: str) -> OutreachBrief | None:
        cursor = self._conn.execute(
            "SELECT payload FROM outreach_briefs WHERE person_id = ?", (person_id,)
        )
        row: tuple[str] | None = cursor.fetchone()
        return OutreachBrief.model_validate_json(row[0]) if row else None

    def save_briefing_schedule(self, schedule: BriefingSchedule) -> None:
        """Store the one standing briefing, replacing any earlier answers."""
        self._conn.execute(
            "INSERT INTO briefing_schedule (id, payload, saved_at) VALUES (1, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET payload = excluded.payload,"
            " saved_at = excluded.saved_at",
            (schedule.model_dump_json(), schedule.saved_at.isoformat()),
        )
        self._conn.commit()

    def get_briefing_schedule(self) -> BriefingSchedule | None:
        row = self._conn.execute("SELECT payload FROM briefing_schedule WHERE id = 1").fetchone()
        return BriefingSchedule.model_validate_json(row[0]) if row else None

    def save_introducer_brief_state(self, state: IntroducerBriefState) -> None:
        self._conn.execute(
            "INSERT INTO introducer_brief_state (id, payload, saved_at) VALUES (1, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET payload = excluded.payload,"
            " saved_at = excluded.saved_at",
            (state.model_dump_json(), state.updated_at.isoformat()),
        )
        self._conn.commit()

    def get_introducer_brief_state(self) -> IntroducerBriefState:
        row = self._conn.execute(
            "SELECT payload FROM introducer_brief_state WHERE id = 1"
        ).fetchone()
        return IntroducerBriefState.model_validate_json(row[0]) if row else IntroducerBriefState()

    def record_published_artifact(self, artifact: PublishedArtifact) -> None:
        """Remember where this kind of view was published, replacing any
        earlier record for it.

        Replace rather than append: there is one current page per kind, and
        a list of former URLs is a list of pages that are now wrong. The
        client's own update semantics work the same way — republishing
        keeps the URL and overwrites what is there.
        """
        self._conn.execute(
            "INSERT INTO published_artifacts (kind, payload, published_at) VALUES (?, ?, ?)"
            " ON CONFLICT(kind) DO UPDATE SET payload = excluded.payload,"
            " published_at = excluded.published_at",
            (artifact.kind, artifact.model_dump_json(), artifact.published_at.isoformat()),
        )
        self._conn.commit()

    def get_published_artifact(self, kind: str) -> PublishedArtifact | None:
        row = self._conn.execute(
            "SELECT payload FROM published_artifacts WHERE kind = ?", (kind,)
        ).fetchone()
        return PublishedArtifact.model_validate_json(row[0]) if row else None

    def list_published_artifacts(self) -> list[PublishedArtifact]:
        rows = self._conn.execute(
            "SELECT payload FROM published_artifacts ORDER BY published_at DESC"
        ).fetchall()
        return [PublishedArtifact.model_validate_json(row[0]) for row in rows]

    def forget_published_artifact(self, kind: str) -> bool:
        cursor = self._conn.execute("DELETE FROM published_artifacts WHERE kind = ?", (kind,))
        self._conn.commit()
        return cursor.rowcount > 0

    def add_company_source(self, source: CompanySource) -> bool:
        """Record a user-approved research URL; False if it was already approved."""
        try:
            self._conn.execute(
                "INSERT INTO company_sources (company_key, url, payload, added_at)"
                " VALUES (?, ?, ?, ?)",
                (
                    source.company_key,
                    source.url,
                    source.model_dump_json(),
                    source.added_at.isoformat(),
                ),
            )
        except sqlite3.IntegrityError:
            return False
        self._conn.commit()
        return True

    def set_company_source_paused(self, company_key: str, url: str, paused: bool) -> None:
        row = self._conn.execute(
            "SELECT payload FROM company_sources WHERE company_key = ? AND url = ?",
            (company_key, url),
        ).fetchone()
        if row is None:
            raise ValueError("unknown approved source")
        source = CompanySource.model_validate_json(row[0]).model_copy(update={"paused": paused})
        self._conn.execute(
            "UPDATE company_sources SET payload = ? WHERE company_key = ? AND url = ?",
            (source.model_dump_json(), company_key, url),
        )
        self._conn.commit()

    def set_company_source_retention(self, company_key: str, url: str, retain: bool) -> bool:
        """Flip the retain flag on an already-approved source; False if unknown.

        Approval is not re-litigated here — the page is already approved and
        the fetch is unchanged. Only what is kept afterwards moves, which is
        why this is an update rather than a remove-and-re-add (that would
        throw away the snapshot the diff depends on).
        """
        cursor = self._conn.execute(
            "SELECT payload FROM company_sources WHERE company_key = ? AND url = ?",
            (company_key, url),
        )
        row: tuple[str] | None = cursor.fetchone()
        if row is None:
            return False
        updated = CompanySource.model_validate_json(row[0]).model_copy(update={"retain": retain})
        self._conn.execute(
            "UPDATE company_sources SET payload = ? WHERE company_key = ? AND url = ?",
            (updated.model_dump_json(), company_key, url),
        )
        self._conn.commit()
        return True

    def remove_company_source(self, company_key: str, url: str) -> bool:
        cursor = self._conn.execute(
            "DELETE FROM company_sources WHERE company_key = ? AND url = ?",
            (company_key, url),
        )
        self._conn.execute(
            "DELETE FROM research_snapshots WHERE company_key = ? AND url = ?",
            (company_key, url),
        )
        self._conn.execute(
            "DELETE FROM new_link_events WHERE company_key = ? AND source_url = ?",
            (company_key, url),
        )
        self._conn.execute(
            "DELETE FROM pending_job_links WHERE company_key = ? AND source_url = ?",
            (company_key, url),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def list_company_sources(self, company_key: str) -> list[CompanySource]:
        cursor = self._conn.execute(
            "SELECT payload FROM company_sources WHERE company_key = ? ORDER BY added_at, url",
            (company_key,),
        )
        return [CompanySource.model_validate_json(row[0]) for row in cursor.fetchall()]

    def save_transcript_source(self, source: TranscriptSource) -> None:
        self._conn.execute(
            "INSERT INTO transcript_sources (source_id, payload) VALUES (?, ?)"
            " ON CONFLICT(source_id) DO UPDATE SET payload = excluded.payload",
            (source.source_id, source.model_dump_json()),
        )
        self._conn.commit()

    def get_transcript_source(self, source_id: str) -> TranscriptSource | None:
        row = self._conn.execute(
            "SELECT payload FROM transcript_sources WHERE source_id = ?", (source_id,)
        ).fetchone()
        return TranscriptSource.model_validate_json(row[0]) if row else None

    def list_transcript_sources(self) -> list[TranscriptSource]:
        cursor = self._conn.execute("SELECT payload FROM transcript_sources ORDER BY source_id")
        return [TranscriptSource.model_validate_json(row[0]) for row in cursor.fetchall()]

    def delete_transcript_source(self, source_id: str) -> None:
        self._conn.execute("DELETE FROM transcript_sources WHERE source_id = ?", (source_id,))
        self._conn.commit()

    def transcript_ledger_hash(self, source_id: str, external_id: str) -> str | None:
        """The content hash last recorded for this item, if it has been fetched."""
        row = self._conn.execute(
            "SELECT content_hash FROM transcript_sources_ledger"
            " WHERE source_id = ? AND external_id = ?",
            (source_id, external_id),
        ).fetchone()
        return str(row[0]) if row else None

    def record_transcript(
        self,
        source_id: str,
        external_id: str,
        content_hash: str,
        fetched_at: datetime,
        status: str,
        *,
        link: str = "",
        started_at: datetime | None = None,
        attendees: list[str] | None = None,
    ) -> None:
        """Ledger entry for an item; a stored original also gets its own row."""
        fetched = fetched_at.astimezone(UTC).isoformat()
        self._conn.execute(
            "INSERT INTO transcript_sources_ledger"
            " (source_id, external_id, content_hash, fetched_at, status) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(source_id, external_id) DO UPDATE SET content_hash ="
            " excluded.content_hash, fetched_at = excluded.fetched_at, status = excluded.status",
            (source_id, external_id, content_hash, fetched, status),
        )
        if status == "stored":
            self._conn.execute(
                "INSERT OR REPLACE INTO transcript_originals (source_id, external_id,"
                " content_hash, fetched_at, started_at, link, attendees) VALUES (?,?,?,?,?,?,?)",
                (
                    source_id,
                    external_id,
                    content_hash,
                    fetched,
                    started_at.isoformat() if started_at else None,
                    link,
                    json.dumps(attendees or []),
                ),
            )
        self._conn.commit()

    def keep_transcript_link_only(
        self, source_id: str, external_id: str, link: str, meeting_date: str
    ) -> None:
        """Keep the link and date, and forget any earlier originals."""
        self._conn.execute(
            "DELETE FROM transcript_originals WHERE source_id = ? AND external_id = ?",
            (source_id, external_id),
        )
        self._conn.execute(
            "INSERT OR REPLACE INTO transcript_links VALUES (?, ?, ?, ?)",
            (source_id, external_id, link, meeting_date),
        )
        self._conn.commit()

    def transcript_link(self, source_id: str, external_id: str) -> tuple[str, str] | None:
        row = self._conn.execute(
            "SELECT link, meeting_date FROM transcript_links"
            " WHERE source_id = ? AND external_id = ?",
            (source_id, external_id),
        ).fetchone()
        return (str(row[0]), str(row[1])) if row else None

    def transcript_originals_fetched_before(self, cutoff: datetime) -> list[tuple[str, str, str]]:
        cursor = self._conn.execute(
            "SELECT source_id, external_id, content_hash FROM transcript_originals"
            " WHERE expired = 0 AND fetched_at < ?",
            (cutoff.astimezone(UTC).isoformat(),),
        )
        return [(row[0], row[1], row[2]) for row in cursor.fetchall()]

    def expire_transcript_original(
        self, source_id: str, external_id: str, content_hash: str
    ) -> None:
        self._conn.execute(
            "UPDATE transcript_originals SET expired = 1"
            " WHERE source_id = ? AND external_id = ? AND content_hash = ?",
            (source_id, external_id, content_hash),
        )
        self._conn.commit()

    def transcript_original_times(self) -> list[tuple[str, str, datetime, list[str]]]:
        cursor = self._conn.execute(
            "SELECT source_id, external_id, started_at, attendees FROM transcript_originals"
            " WHERE started_at IS NOT NULL"
        )
        return [
            (row[0], row[1], datetime.fromisoformat(row[2]), json.loads(row[3]))
            for row in cursor.fetchall()
        ]

    def save_research_snapshot(self, snapshot: ResearchSnapshot) -> None:
        """One snapshot per (company, url): refreshed, not archived."""
        self._conn.execute(
            "INSERT INTO research_snapshots (company_key, url, payload, fetched_at)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(company_key, url) DO UPDATE SET"
            " payload = excluded.payload, fetched_at = excluded.fetched_at",
            (
                snapshot.company_key,
                snapshot.url,
                snapshot.model_dump_json(),
                snapshot.fetched_at.isoformat(),
            ),
        )
        self._conn.commit()

    def get_research_snapshot(self, company_key: str, url: str) -> ResearchSnapshot | None:
        cursor = self._conn.execute(
            "SELECT payload FROM research_snapshots WHERE company_key = ? AND url = ?",
            (company_key, url),
        )
        row: tuple[str] | None = cursor.fetchone()
        return ResearchSnapshot.model_validate_json(row[0]) if row else None

    def record_new_links(
        self, company_key: str, source_url: str, links: list[str], discovered_at: datetime
    ) -> None:
        """Append newly-diffed links to the accumulating history a dossier reads
        from. Idempotent per (company_key, url): first sighting wins, so a link
        that later drops out of a snapshot and re-diffs as 'new' again does not
        reset its discovered_at."""
        if not links:
            return
        for link in links:
            self._conn.execute(
                "INSERT INTO new_link_events (company_key, url, source_url, discovered_at)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT(company_key, url) DO NOTHING",
                (company_key, link, source_url, discovered_at.isoformat()),
            )
        self._conn.commit()

    def list_new_links_since(self, company_key: str, since: datetime | None) -> list[NewLinkEvent]:
        """Every accumulated new-link event for a company, oldest first. `since`
        of None returns the full history (there has never been a dossier)."""
        if since is None:
            cursor = self._conn.execute(
                "SELECT url, source_url, discovered_at FROM new_link_events"
                " WHERE company_key = ? ORDER BY discovered_at",
                (company_key,),
            )
        else:
            cursor = self._conn.execute(
                "SELECT url, source_url, discovered_at FROM new_link_events"
                " WHERE company_key = ? AND discovered_at > ? ORDER BY discovered_at",
                (company_key, since.isoformat()),
            )
        return [
            NewLinkEvent(
                company_key=company_key,
                url=url,
                source_url=source_url,
                discovered_at=datetime.fromisoformat(discovered_at),
            )
            for url, source_url, discovered_at in cursor.fetchall()
        ]

    def add_pending_job_links(
        self, company_key: str, source_url: str, links: list[str], seen_at: datetime
    ) -> None:
        """Record job-ish links not yet given a scoring outcome (#481). Idempotent
        per (company_key, url): first sighting wins, so a link still pending after
        several runs keeps its original first_seen_at rather than looking freshly
        discovered."""
        if not links:
            return
        for link in links:
            self._conn.execute(
                "INSERT INTO pending_job_links (company_key, url, source_url, first_seen_at)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT(company_key, url) DO NOTHING",
                (company_key, link, source_url, seen_at.isoformat()),
            )
        self._conn.commit()

    def list_pending_job_links(self, company_key: str, source_url: str) -> list[str]:
        """Job-ish links carried forward from a prior run's budget skip, oldest
        first — a scoring pass should look at these before whatever the current
        run's diff surfaces, so a link does not wait indefinitely behind a
        never-ending stream of fresher ones."""
        cursor = self._conn.execute(
            "SELECT url FROM pending_job_links"
            " WHERE company_key = ? AND source_url = ? ORDER BY first_seen_at",
            (company_key, source_url),
        )
        return [row[0] for row in cursor.fetchall()]

    def resolve_pending_job_links(self, company_key: str, links: list[str]) -> None:
        """Drop links that received an actual outcome this run — scored,
        filtered, or a per-link fetch/judge failure. Only a budget skip is
        meant to leave a row behind."""
        if not links:
            return
        self._conn.executemany(
            "DELETE FROM pending_job_links WHERE company_key = ? AND url = ?",
            [(company_key, link) for link in links],
        )
        self._conn.commit()

    def get_dossier_generated_at(self, company_key: str) -> datetime | None:
        cursor = self._conn.execute(
            "SELECT last_generated_at FROM dossier_state WHERE company_key = ?", (company_key,)
        )
        row: tuple[str] | None = cursor.fetchone()
        return datetime.fromisoformat(row[0]) if row else None

    def mark_dossier_generated(self, company_key: str, generated_at: datetime) -> None:
        self._conn.execute(
            "INSERT INTO dossier_state (company_key, last_generated_at) VALUES (?, ?)"
            " ON CONFLICT(company_key) DO UPDATE SET last_generated_at = excluded.last_generated_at",
            (company_key, generated_at.isoformat()),
        )
        self._conn.commit()

    def move_company_sources(self, old_key: str, new_key: str, new_name: str) -> int:
        """Re-key every company_sources/research_snapshots row from old_key to new_key,
        renaming the denormalized display name. A row already present at new_key for the
        same url is left as-is (no overwrite). Returns the number of sources moved."""
        moved = 0
        for url, payload in self._conn.execute(
            "SELECT url, payload FROM company_sources WHERE company_key = ?", (old_key,)
        ).fetchall():
            source = CompanySource.model_validate_json(payload)
            renamed = source.model_copy(update={"company_key": new_key, "company_name": new_name})
            try:
                self._conn.execute(
                    "INSERT INTO company_sources (company_key, url, payload, added_at)"
                    " VALUES (?, ?, ?, ?)",
                    (new_key, url, renamed.model_dump_json(), renamed.added_at.isoformat()),
                )
                moved += 1
            except sqlite3.IntegrityError:
                pass
        self._conn.execute("DELETE FROM company_sources WHERE company_key = ?", (old_key,))
        for url, payload in self._conn.execute(
            "SELECT url, payload FROM research_snapshots WHERE company_key = ?", (old_key,)
        ).fetchall():
            self._conn.execute(
                "INSERT INTO research_snapshots (company_key, url, payload, fetched_at)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT(company_key, url) DO NOTHING",
                (new_key, url, payload, datetime.now(UTC).isoformat()),
            )
        self._conn.execute("DELETE FROM research_snapshots WHERE company_key = ?", (old_key,))
        for url, source_url, discovered_at in self._conn.execute(
            "SELECT url, source_url, discovered_at FROM new_link_events WHERE company_key = ?",
            (old_key,),
        ).fetchall():
            self._conn.execute(
                "INSERT INTO new_link_events (company_key, url, source_url, discovered_at)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT(company_key, url) DO NOTHING",
                (new_key, url, source_url, discovered_at),
            )
        self._conn.execute("DELETE FROM new_link_events WHERE company_key = ?", (old_key,))
        for url, source_url, first_seen_at in self._conn.execute(
            "SELECT url, source_url, first_seen_at FROM pending_job_links WHERE company_key = ?",
            (old_key,),
        ).fetchall():
            self._conn.execute(
                "INSERT INTO pending_job_links (company_key, url, source_url, first_seen_at)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT(company_key, url) DO NOTHING",
                (new_key, url, source_url, first_seen_at),
            )
        self._conn.execute("DELETE FROM pending_job_links WHERE company_key = ?", (old_key,))
        dossier_row: tuple[str] | None = self._conn.execute(
            "SELECT last_generated_at FROM dossier_state WHERE company_key = ?", (old_key,)
        ).fetchone()
        if dossier_row is not None:
            self._conn.execute(
                "INSERT INTO dossier_state (company_key, last_generated_at) VALUES (?, ?)"
                " ON CONFLICT(company_key) DO UPDATE SET"
                " last_generated_at = excluded.last_generated_at",
                (new_key, dossier_row[0]),
            )
            self._conn.execute("DELETE FROM dossier_state WHERE company_key = ?", (old_key,))
        self._conn.commit()
        return moved

    def delete_company_sources(self, company_key: str) -> int:
        """Delete every approved source, research snapshot, new-link history,
        pending-job-link backlog, and dossier cursor for a company."""
        cursor = self._conn.execute(
            "DELETE FROM company_sources WHERE company_key = ?", (company_key,)
        )
        self._conn.execute("DELETE FROM research_snapshots WHERE company_key = ?", (company_key,))
        self._conn.execute("DELETE FROM new_link_events WHERE company_key = ?", (company_key,))
        self._conn.execute("DELETE FROM pending_job_links WHERE company_key = ?", (company_key,))
        self._conn.execute("DELETE FROM dossier_state WHERE company_key = ?", (company_key,))
        self._conn.commit()
        return cursor.rowcount

    def move_pov_card(self, old_id: str, new_id: str) -> bool:
        """Re-key a stored card's identity (company rename). If a card already exists at
        new_id, the old one is dropped instead of overwriting it. The move is an
        in-place UPDATE: re-inserting under the same card_id would collide with the
        still-present original row's primary key (#62)."""
        card = self.get_pov_card(old_id)
        if card is None:
            return False
        if self.get_pov_card(new_id) is None:
            self._conn.execute(
                "UPDATE pov_cards SET person_id = ? WHERE person_id = ?", (new_id, old_id)
            )
        else:
            self._conn.execute("DELETE FROM pov_cards WHERE person_id = ?", (old_id,))
        self._conn.commit()
        return True

    def delete_pov_card(self, subject_id: str) -> bool:
        cursor = self._conn.execute("DELETE FROM pov_cards WHERE person_id = ?", (subject_id,))
        self._conn.commit()
        return cursor.rowcount > 0

    def has_external_url(self, url: str) -> bool:
        cursor = self._conn.execute(
            "SELECT 1 FROM external_documents WHERE json_extract(payload, '$.url') = ? LIMIT 1",
            (url,),
        )
        return cursor.fetchone() is not None

    def count_external_documents(self) -> int:
        cursor = self._conn.execute("SELECT COUNT(*) FROM external_documents")
        count: int = cursor.fetchone()[0]
        return count

    def get_corpus_body(self, doc_id: str) -> str | None:
        cursor = self._conn.execute("SELECT body FROM corpus_fts WHERE doc_id = ?", (doc_id,))
        row: tuple[str] | None = cursor.fetchone()
        return row[0] if row else None

    def get_external_body(self, doc_id: str) -> str | None:
        cursor = self._conn.execute("SELECT body FROM external_fts WHERE doc_id = ?", (doc_id,))
        row: tuple[str] | None = cursor.fetchone()
        return row[0] if row else None

    def upsert_embedding(
        self, doc_id: str, scope: str, provider: str, model: str, vector: list[float]
    ) -> None:
        """Store a document's vector; re-embedding replaces the previous vector."""
        blob = array("f", vector).tobytes()
        self._conn.execute(
            "INSERT INTO embeddings (doc_id, scope, provider, model, dim, vector, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(doc_id) DO UPDATE SET scope = excluded.scope,"
            " provider = excluded.provider, model = excluded.model, dim = excluded.dim,"
            " vector = excluded.vector, created_at = excluded.created_at",
            (
                doc_id,
                scope,
                provider,
                model,
                len(vector),
                blob,
                datetime.now(UTC).isoformat(),
            ),
        )
        self._conn.commit()

    def get_embedding(self, doc_id: str) -> tuple[list[float], str, str] | None:
        """Return (vector, provider, model) for a document, if embedded."""
        cursor = self._conn.execute(
            "SELECT vector, provider, model FROM embeddings WHERE doc_id = ?", (doc_id,)
        )
        row: tuple[bytes, str, str] | None = cursor.fetchone()
        if row is None:
            return None
        vector = array("f")
        vector.frombytes(row[0])
        return list(vector), row[1], row[2]

    def count_embeddings(self) -> int:
        cursor = self._conn.execute("SELECT COUNT(*) FROM embeddings")
        count: int = cursor.fetchone()[0]
        return count

    def embedding_models_in_use(self) -> set[tuple[str, str]]:
        cursor = self._conn.execute("SELECT DISTINCT provider, model FROM embeddings")
        return {(row[0], row[1]) for row in cursor.fetchall()}

    def add_heap_item(self, item: HeapItem) -> None:
        self._conn.execute(
            "INSERT INTO heap_items (item_id, payload, added_at) VALUES (?, ?, ?)",
            (item.item_id, item.model_dump_json(), item.added_at.isoformat()),
        )
        self._conn.commit()

    def list_heap_items(self) -> list[HeapItem]:
        cursor = self._conn.execute("SELECT payload FROM heap_items ORDER BY added_at")
        return [HeapItem.model_validate_json(row[0]) for row in cursor.fetchall()]

    def delete_heap_item(self, item_id: str) -> bool:
        cursor = self._conn.execute("DELETE FROM heap_items WHERE item_id = ?", (item_id,))
        self._conn.commit()
        return cursor.rowcount > 0

    def add_example(self, example: Example) -> None:
        self._conn.execute(
            "INSERT INTO examples (example_id, verdict, kind, payload, saved_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                example.example_id,
                str(example.verdict),
                example.kind,
                example.model_dump_json(),
                example.saved_at.isoformat(),
            ),
        )
        self._conn.commit()

    def list_examples(self, kind: str = "", verdict: str = "") -> list[Example]:
        """Newest first. Empty filters mean no filter, not "match empty"."""
        clauses, params = [], []
        if kind.strip():
            clauses.append("kind = ?")
            params.append(kind.strip().lower())
        if verdict.strip():
            clauses.append("verdict = ?")
            params.append(verdict.strip().lower())
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        cursor = self._conn.execute(
            f"SELECT payload FROM examples{where} ORDER BY saved_at DESC",
            params,  # noqa: S608
        )
        return [Example.model_validate_json(row[0]) for row in cursor.fetchall()]

    def example_kinds(self) -> list[tuple[str, int]]:
        """(kind, count) for every kind stored, commonest first — how a
        free-text vocabulary is kept visible instead of drifting quietly."""
        cursor = self._conn.execute(
            "SELECT kind, COUNT(*) FROM examples GROUP BY kind ORDER BY COUNT(*) DESC, kind"
        )
        return [(row[0], row[1]) for row in cursor.fetchall()]

    def delete_example(self, example_id: str) -> bool:
        cursor = self._conn.execute("DELETE FROM examples WHERE example_id = ?", (example_id,))
        self._conn.commit()
        return cursor.rowcount > 0

    def add_commentary_entry(self, entry: CommentaryEntry) -> None:
        """Store one reading (#339). Its own table, read only by callers that
        name it — nothing that walks the evidence stores can reach it."""
        try:
            self._conn.execute(
                "INSERT INTO commentary_entries (entry_id, payload, created_at) VALUES (?, ?, ?)",
                (entry.entry_id, entry.model_dump_json(), entry.created_at.isoformat()),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(f"commentary entry {entry.entry_id} already exists") from exc
        self._conn.commit()

    def list_commentary_entries(self) -> list[CommentaryEntry]:
        cursor = self._conn.execute(
            "SELECT payload FROM commentary_entries ORDER BY created_at, entry_id"
        )
        return [CommentaryEntry.model_validate_json(row[0]) for row in cursor.fetchall()]

    def get_commentary_entry(self, entry_id: str) -> CommentaryEntry | None:
        cursor = self._conn.execute(
            "SELECT payload FROM commentary_entries WHERE entry_id = ?", (entry_id,)
        )
        row: tuple[str] | None = cursor.fetchone()
        return CommentaryEntry.model_validate_json(row[0]) if row else None

    def delete_commentary_entry(self, entry_id: str) -> bool:
        cursor = self._conn.execute(
            "DELETE FROM commentary_entries WHERE entry_id = ?", (entry_id,)
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def add_operator_answer(self, answer: OperatorAnswer) -> None:
        """Store one answer to the operator's question (#224).

        Its own table, like commentary: nothing that walks the evidence
        stores can reach it, and nothing needs to remember to exclude it.
        """
        try:
            self._conn.execute(
                "INSERT INTO operator_answers (answer_id, question_id, payload, created_at) "
                "VALUES (?, ?, ?, ?)",
                (
                    answer.answer_id,
                    answer.question_id,
                    answer.model_dump_json(),
                    answer.created_at.isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(
                f"operator answer {answer.answer_id} already exists"
            ) from exc
        self._conn.commit()

    def list_operator_answers(self) -> list[OperatorAnswer]:
        cursor = self._conn.execute(
            "SELECT payload FROM operator_answers ORDER BY created_at, answer_id"
        )
        return [OperatorAnswer.model_validate_json(row[0]) for row in cursor.fetchall()]

    def answered_question_ids(self) -> set[str]:
        """Which operator questions this workspace has already answered.

        The whole of a question's delivery state: no seen-marker file, and
        so no fourth call site that can forget to write one. A question with
        no answer here is still outstanding, which is exactly how every
        computed next action behaves.
        """
        cursor = self._conn.execute("SELECT DISTINCT question_id FROM operator_answers")
        return {row[0] for row in cursor.fetchall()}

    def delete_operator_answer(self, answer_id: str) -> bool:
        """Remove one answer — the person's own words stay theirs to withdraw."""
        cursor = self._conn.execute(
            "DELETE FROM operator_answers WHERE answer_id = ?", (answer_id,)
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def record_delivered_message(self, message: DeliveredMessage) -> bool:
        """Keep the operator's words as this account was shown them (#382).

        Returns False when this message was already recorded. `INSERT OR
        IGNORE` rather than an upsert, keyed by the broadcast id: delivery
        is best-effort and can genuinely happen twice — a seen-marker that
        could not be written means the message is shown again — and the
        FIRST delivery is the honest answer to "when were you told". An
        upsert would quietly re-date it, and a plain INSERT would raise on
        a path whose whole contract is that it never breaks the surface
        that just showed the message.
        """
        cursor = self._conn.execute(
            "INSERT OR IGNORE INTO delivered_messages (message_id, payload, delivered_at)"
            " VALUES (?, ?, ?)",
            (
                message.message_id,
                message.model_dump_json(),
                message.delivered_at.isoformat(),
            ),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def list_delivered_messages(self, limit: int = 20) -> list[DeliveredMessage]:
        """Messages this account was shown, most recent delivery first.

        Ordered by delivery rather than by the operator's id, because the id
        is opaque by design (RFC-065) and sorting on it would impose an
        order the operator never promised. `rowid` breaks ties so two
        messages delivered inside the same clock tick still come back in the
        order they arrived.
        """
        cursor = self._conn.execute(
            "SELECT payload FROM delivered_messages ORDER BY delivered_at DESC, rowid DESC LIMIT ?",
            (limit,),
        )
        return [DeliveredMessage.model_validate_json(row[0]) for row in cursor.fetchall()]

    def add_model_usage(self, usage: ModelUsage) -> None:
        self._conn.execute(
            "INSERT INTO model_usage (usage_id, recorded_at, capability, provider, model, payer, "
            "input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, "
            "search_result_count, latency_ms, caller_name) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                usage.usage_id,
                usage.recorded_at.isoformat(),
                usage.capability,
                usage.provider,
                usage.model,
                usage.payer.value,
                usage.input_tokens,
                usage.output_tokens,
                usage.cache_read_tokens,
                usage.cache_write_tokens,
                usage.search_result_count,
                usage.latency_ms,
                usage.caller_name,
            ),
        )
        self._conn.commit()

    def list_model_usage(self, limit: int = 1000) -> list[ModelUsage]:
        cursor = self._conn.execute(
            "SELECT usage_id, recorded_at, capability, provider, model, payer, input_tokens, "
            "output_tokens, cache_read_tokens, cache_write_tokens, search_result_count, "
            "latency_ms, caller_name FROM model_usage "
            "ORDER BY recorded_at DESC, rowid DESC LIMIT ?",
            (limit,),
        )
        return [
            ModelUsage(
                usage_id=row[0],
                recorded_at=datetime.fromisoformat(row[1]),
                capability=row[2],
                provider=row[3],
                model=row[4],
                payer=row[5],
                input_tokens=row[6],
                output_tokens=row[7],
                cache_read_tokens=row[8],
                cache_write_tokens=row[9],
                search_result_count=row[10],
                latency_ms=row[11],
                caller_name=row[12],
            )
            for row in cursor.fetchall()
        ]

    def count_commentary_entries(self) -> int:
        cursor = self._conn.execute("SELECT COUNT(*) FROM commentary_entries")
        count: int = cursor.fetchone()[0]
        return count

    def search_external(self, query: str, limit: int = 10) -> list[tuple[ExternalDocument, str]]:
        """Full-text search over people's writing; returns (document, snippet) by rank."""
        try:
            cursor = self._conn.execute(
                "SELECT e.payload, snippet(external_fts, 2, '[', ']', ' … ', 20)"
                " FROM external_fts JOIN external_documents e ON e.doc_id = external_fts.doc_id"
                " WHERE external_fts MATCH ? ORDER BY rank LIMIT ?",
                (query, limit),
            )
            rows: list[tuple[str, str]] = cursor.fetchall()
        except sqlite3.OperationalError as exc:
            raise CorpusSearchError(
                f"search query {query!r} could not be parsed ({exc}). "
                "Use plain words, quoted phrases, or AND/OR/NOT."
            ) from exc
        return [
            (ExternalDocument.model_validate_json(payload), snippet) for payload, snippet in rows
        ]

    def search_corpus(self, query: str, limit: int = 10) -> list[tuple[CorpusDocument, str]]:
        """Full-text search; returns (document, snippet) ranked by relevance."""
        try:
            cursor = self._conn.execute(
                "SELECT c.payload, snippet(corpus_fts, 2, '[', ']', ' … ', 20)"
                " FROM corpus_fts JOIN corpus_documents c ON c.doc_id = corpus_fts.doc_id"
                " WHERE corpus_fts MATCH ? ORDER BY rank LIMIT ?",
                (query, limit),
            )
            rows: list[tuple[str, str]] = cursor.fetchall()
        except sqlite3.OperationalError as exc:
            raise CorpusSearchError(
                f"search query {query!r} could not be parsed ({exc}). "
                "Use plain words, quoted phrases, or AND/OR/NOT."
            ) from exc
        return [(CorpusDocument.model_validate_json(payload), snippet) for payload, snippet in rows]
