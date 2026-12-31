"""One loose match key for names (#635): display as given, match however typed."""

import json
import sqlite3
from pathlib import Path

import pytest

from wingman.application.people import match_people, name_collision_notes
from wingman.domain.names import name_key
from wingman.domain.person import Person, PersonOrigin
from wingman.infrastructure.storage import Storage

NFC = "Jos\u00e9 N\u00fa\u00f1ez"
NFD = "Jose\u0301 Nu\u0301n\u0303ez"


@pytest.mark.parametrize(
    "typed", [NFC, NFD, "Jose Nunez", "JOSE  NUNEZ", " jose\tnunez ", "JOSÉ NÚÑEZ"]
)
def test_every_form_of_a_name_has_one_key(typed: str) -> None:
    assert name_key(typed) == "jose nunez"


def test_compatibility_forms_and_case_fold_too() -> None:
    assert name_key("Ｒúna") == "runa"  # fullwidth R, accented u
    assert name_key("Straße") == "strasse"


def test_a_name_stored_in_one_form_is_found_in_every_other(tmp_path: Path) -> None:
    with Storage(tmp_path / "w.db") as storage:
        storage.add_person(Person(name=NFD, origin=PersonOrigin.MANUAL))
        for typed in (NFC, "Jose Nunez", "jose nunez"):
            found = match_people(storage, typed)
            assert [p.name for p in found] == [NFD], typed
        # Display keeps exactly what was given.
        assert storage.list_people()[0].name == NFD


def _legacy_db(path: Path) -> None:
    """A workspace from before #635: keys were lower-case and space-collapsed only."""
    with Storage(path) as storage:
        storage.add_person(Person(name="René Dupont", origin=PersonOrigin.MANUAL))
        storage.add_person(Person(name="Rúna Jónsdóttir", origin=PersonOrigin.MANUAL))
    conn = sqlite3.connect(path)
    conn.execute("DELETE FROM schema_migrations WHERE name = '635_name_keys'")
    conn.execute("DELETE FROM name_key_collisions")
    for person_id, raw in conn.execute("SELECT person_id, payload FROM people").fetchall():
        old = " ".join(json.loads(raw)["name"].lower().split())
        conn.execute("UPDATE people SET name_key = ? WHERE person_id = ?", (old, person_id))
    # Under the old key these two were distinct, so both could be stored.
    later = Person(name="Rene Dupont", origin=PersonOrigin.MANUAL)
    conn.execute(
        "INSERT INTO people (person_id, name_key, payload, created_at) VALUES (?, ?, ?, ?)",
        (later.person_id, "rene dupont", later.model_dump_json(), "2999-01-01T00:00:00+00:00"),
    )
    # A company keyed the old way, referenced from a source and a subject log.
    conn.execute(
        "INSERT INTO company_sources (company_key, url, payload, added_at) VALUES (?, ?, ?, ?)",
        (
            "société générale",
            "https://example.com/about",
            json.dumps(
                {
                    "company_key": "société générale",
                    "company_name": "Société Générale",
                    "url": "https://example.com/about",
                }
            ),
            "2026-01-01T00:00:00+00:00",
        ),
    )
    conn.execute(
        "INSERT INTO log_links (entry_id, subject_kind, subject_id, label) VALUES (?, ?, ?, ?)",
        ("e1", "company", "société générale", "Société Générale"),
    )
    conn.commit()
    conn.close()


def test_the_migration_rekeys_and_never_merges(tmp_path: Path) -> None:
    path = tmp_path / "w.db"
    _legacy_db(path)
    with Storage(path) as storage:
        people = {p.name: p for p in storage.list_people()}
        # Both Renés still exist; the first keeps the shared key.
        assert set(people) == {"René Dupont", "Rene Dupont", "Rúna Jónsdóttir"}
        assert storage.find_person_by_name_key("rene dupont").name == "René Dupont"  # type: ignore[union-attr]
        assert storage.find_person_by_name_key("runa jonsdottir") is not None
        collisions = storage.list_name_key_collisions()
        assert collisions == [("people", "René Dupont", "Rene Dupont", "rene dupont")]
        notes = name_collision_notes(storage)
        assert len(notes) == 1 and "'Rene Dupont' and 'René Dupont'" in notes[0]
        # Company keys moved everywhere they are stored, payloads included.
        conn = storage._conn
        assert conn.execute("SELECT company_key FROM company_sources").fetchone()[0] == (
            "societe generale"
        )
        payload = json.loads(conn.execute("SELECT payload FROM company_sources").fetchone()[0])
        assert payload["company_key"] == "societe generale"
        assert payload["company_name"] == "Société Générale"
        assert conn.execute("SELECT subject_id FROM log_links").fetchone()[0] == (
            "societe generale"
        )


def test_the_migration_runs_once(tmp_path: Path) -> None:
    path = tmp_path / "w.db"
    _legacy_db(path)
    with Storage(path):
        pass
    with Storage(path) as storage:
        assert len(storage.list_name_key_collisions()) == 1


def test_a_row_kept_apart_can_still_be_updated(tmp_path: Path) -> None:
    path = tmp_path / "w.db"
    _legacy_db(path)
    with Storage(path) as storage:
        kept_apart = next(p for p in storage.list_people() if p.name == "Rene Dupont")
        storage.update_person(kept_apart.model_copy(update={"company": "Acme"}))
        again = storage.get_person(kept_apart.person_id)
        assert again is not None and again.company == "Acme"


def test_an_old_style_key_still_finds_the_person(tmp_path: Path) -> None:
    """Callers that built a key the old way (lower-case only) still resolve."""
    with Storage(tmp_path / "w.db") as storage:
        storage.add_person(Person(name=NFC, origin=PersonOrigin.MANUAL))
        old_style = " ".join(NFC.lower().split())
        found = storage.find_person_by_name_key(old_style)
        assert found is not None and found.name == NFC


def test_an_accented_initiative_resolves_by_its_own_name(tmp_path: Path) -> None:
    from wingman.application.subjects import add_subject, resolve_subject
    from wingman.domain.subject import SubjectKind

    with Storage(tmp_path / "w.db") as storage:
        add_subject(SubjectKind.INITIATIVE, "Café launch", storage)
        for typed in ("Café launch", "cafe LAUNCH"):
            ref = resolve_subject(SubjectKind.INITIATIVE, typed, storage)
            assert ref.label == "Café launch"


def test_company_references_in_content_targets_and_subject_payloads_move(
    tmp_path: Path,
) -> None:
    path = tmp_path / "w.db"
    _legacy_db(path)
    conn = sqlite3.connect(path)
    conn.execute("DELETE FROM schema_migrations WHERE name = '635_name_keys'")
    conn.execute("DELETE FROM name_key_collisions")
    # Put the legacy company key back where the first migration moved it.
    conn.execute("UPDATE company_sources SET company_key = 'société générale'")
    conn.execute("UPDATE log_links SET subject_id = 'société générale'")
    conn.execute(
        "INSERT INTO content_targets (content_id, target_kind, target_id, label, added_at)"
        " VALUES ('c1', 'company', 'société générale', 'Société Générale', '2026-01-01')"
    )
    payload = {
        "objective_id": "o1",
        "subject": {"kind": "company", "subject_id": "société générale", "label": "SG"},
        "goal": "g",
        "thesis": "t",
        "next_move": "n",
    }
    conn.execute(
        "INSERT INTO subject_objectives (objective_id, subject_kind, subject_id, payload,"
        " updated_at) VALUES ('o1', 'company', 'société générale', ?, '2026-01-01')",
        (json.dumps(payload),),
    )
    conn.commit()
    conn.close()
    with Storage(path) as storage:
        conn2 = storage._conn
        assert conn2.execute("SELECT target_id FROM content_targets").fetchone()[0] == (
            "societe generale"
        )
        row = conn2.execute("SELECT subject_id, payload FROM subject_objectives").fetchone()
        assert row[0] == "societe generale"
        assert json.loads(row[1])["subject"]["subject_id"] == "societe generale"


def test_a_company_feed_anchor_and_themes_card_move_with_the_key(tmp_path: Path) -> None:
    """Codex on PR 751: the anchor and themes card are stored under
    '__company__<key>', so an accented company's must be re-id'd too, with
    its documents, or its feeds and themes vanish after the migration."""
    from wingman.application.company_feeds import get_company_anchor
    from wingman.application.pov import company_card_id
    from wingman.domain.person import ExternalDocument
    from wingman.domain.pov import PovCard

    path = tmp_path / "w.db"
    old_id = "__company__société générale"
    with Storage(path) as storage:
        storage.add_person(
            Person(
                person_id=old_id,
                name="Société Générale (company)",
                company="Société Générale",
                origin=PersonOrigin.MANUAL,
            )
        )
        storage.add_external_document(
            ExternalDocument(
                source_record_id="s1",
                person_id=old_id,
                source_type="feed",
                title="Quarterly note",
                word_count=2,
            ),
            "Quarterly note.",
        )
        storage.save_pov_card(
            PovCard(
                person_id=old_id,
                person_name="Société Générale",
                documents_used=1,
                provider="scripted",
                model="m",
                prompt_version="v",
            )
        )
    conn = sqlite3.connect(path)
    conn.execute("DELETE FROM schema_migrations WHERE name = '635_name_keys'")
    conn.commit()
    conn.close()

    with Storage(path) as storage:
        anchor = get_company_anchor("Société Générale", storage)
        assert anchor is not None
        assert anchor.person_id == "__company__societe generale"
        assert [d.title for d in storage.list_external_documents(anchor.person_id)] == [
            "Quarterly note"
        ]
        card = storage.get_pov_card(company_card_id("societe generale"))
        assert card is not None and card.person_id == anchor.person_id
        assert storage.get_person(old_id) is None
