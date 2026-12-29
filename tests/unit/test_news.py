"""Recent-news snapshots: one public RSS GET, replace-on-refresh, visible failures."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from wingman.application.ingest import IngestError
from wingman.application.news import (
    STALE_AFTER_DAYS,
    build_news_query,
    fetch_person_news,
    mark_news_seen,
    news_key,
)
from wingman.application.people import add_person
from wingman.infrastructure.config import load_config
from wingman.infrastructure.fetch import FetchError
from wingman.infrastructure.storage import Storage

NEWS_RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item><title>Supersimple raises round - TechNews</title>
    <link>https://news.google.com/rss/articles/abc</link>
    <pubDate>Mon, 13 Jul 2026 10:00:00 GMT</pubDate></item>
  <item><title>Untitled junk</title><link>http://insecure.example.com/x</link></item>
  <item><title>Marko Klopets on BI - Podcast</title>
    <link>https://news.google.com/rss/articles/def</link></item>
</channel></rss>
"""


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("WINGMAN_DATA_DIR", str(tmp_path / "ws"))
    config = load_config()
    for directory in (config.data_dir, config.inbox_dir, config.reports_dir):
        directory.mkdir(parents=True)
    return tmp_path


def test_news_query_includes_person_and_company(workspace: Path) -> None:
    config = load_config()
    with Storage(config.db_path) as storage:
        person, _ = add_person("Marko Klopets", storage, company="Supersimple")
        assert build_news_query(person) == '"Marko Klopets" OR "Supersimple"'
        solo, _ = add_person("No Company", storage)
        assert build_news_query(solo) == '"No Company"'


def test_news_fetch_stores_snapshot_and_replaces_it(workspace: Path) -> None:
    config = load_config()
    with Storage(config.db_path) as storage:
        person, _ = add_person("Marko Klopets", storage, company="Supersimple")
        urls: list[str] = []

        def fetcher(url: str) -> bytes:
            urls.append(url)
            return NEWS_RSS

        report = fetch_person_news(person, storage, fetcher=fetcher)
        assert "news.google.com/rss/search" in urls[0]
        assert "%22Marko%20Klopets%22" in urls[0]
        # the non-https item was dropped; two survived
        assert report.stored == 2
        stored = storage.list_person_news(person.person_id)
        assert len(stored) == 2
        assert stored[0].published_at is not None

        # refresh replaces, never accumulates
        fetch_person_news(person, storage, fetcher=fetcher)
        assert len(storage.list_person_news(person.person_id)) == 2


def test_news_fetch_failure_keeps_the_old_snapshot(workspace: Path) -> None:
    config = load_config()
    with Storage(config.db_path) as storage:
        person, _ = add_person("Marko Klopets", storage)
        fetch_person_news(person, storage, fetcher=lambda url: NEWS_RSS)
        before = storage.list_person_news(person.person_id)

        def failing(url: str) -> bytes:
            raise FetchError("HTTP Error 429")

        with pytest.raises(IngestError, match="snapshot was kept"):
            fetch_person_news(person, storage, fetcher=failing)
        assert storage.list_person_news(person.person_id) == before


FIELD_RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item><title>Supersimple Raises $2.2 Million to Rethink How Companies Work With Data in Age of Artificial Intelligence - PR Newswire</title>
    <link>https://news.google.com/rss/articles/real1</link>
    <pubDate>Tue, 02 Apr 2024 10:00:00 GMT</pubDate></item>
  <item><title>This Supersimple Trick Will Make Your Hair Look Great in Photos - Allure</title>
    <link>https://news.google.com/rss/articles/junk1</link>
    <pubDate>Tue, 20 Oct 2015 10:00:00 GMT</pubDate></item>
  <item><title>Here comes Caitie - The Chatham Voice</title>
    <link>https://news.google.com/rss/articles/junk2</link>
    <pubDate>Fri, 29 Aug 2025 10:00:00 GMT</pubDate></item>
  <item><title>4 Marinades to Keep in Your Dinner Arsenal - Oprah.com</title>
    <link>https://news.google.com/rss/articles/junk3</link></item>
  <item><title>My Cats Are Obsessed With This Supersimple Toy: Decorative Peacock Feathers! - Popsugar</title>
    <link>https://news.google.com/rss/articles/junk4</link></item>
  <item><title>Future Today Chosen to Expand Super Simple Songs Beyond YouTube - GlobeNewswire</title>
    <link>https://news.google.com/rss/articles/junk5</link></item>
  <item><title>Marko Klopets on the future of BI - Podcast</title>
    <link>https://news.google.com/rss/articles/real2</link>
    <pubDate>Mon, 13 Jul 2026 10:00:00 GMT</pubDate></item>
</channel></rss>
"""


def test_relevance_filter_on_field_data(workspace: Path) -> None:
    """Regression from the first live run: 'Supersimple' is a common adjective."""
    config = load_config()
    with Storage(config.db_path) as storage:
        person, _ = add_person("Marko Klopets", storage, company="Supersimple")
        report = fetch_person_news(
            person, storage, fetcher=lambda url: FIELD_RSS, now=datetime(2026, 7, 20, tzinfo=UTC)
        )
        # relevance keeps the funding story and the person-name headline;
        # every adjective/'Super Simple Songs' item dropped (issue #97 era).
        # The funding story is itself from 2024 (issue #142) so it's then
        # dropped for staleness — only the genuinely recent item survives.
        assert report.stored == 1 and report.dropped == 5 and report.dropped_stale == 1
        assert report.titles == ["Marko Klopets on the future of BI - Podcast"]
        stored = storage.list_person_news(person.person_id)
        assert len(stored) == 1


def test_staleness_cutoff_boundary(workspace: Path) -> None:
    now = datetime(2026, 7, 20, tzinfo=UTC)
    just_inside = now - timedelta(days=STALE_AFTER_DAYS - 1)
    just_outside = now - timedelta(days=STALE_AFTER_DAYS + 1)
    rss = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item><title>Marko Klopets: still inside the window</title>
    <link>https://news.google.com/rss/articles/inside</link>
    <pubDate>{just_inside.strftime("%a, %d %b %Y %H:%M:%S GMT")}</pubDate></item>
  <item><title>Marko Klopets: just outside the window</title>
    <link>https://news.google.com/rss/articles/outside</link>
    <pubDate>{just_outside.strftime("%a, %d %b %Y %H:%M:%S GMT")}</pubDate></item>
</channel></rss>
""".encode()
    config = load_config()
    with Storage(config.db_path) as storage:
        person, _ = add_person("Marko Klopets", storage)
        report = fetch_person_news(person, storage, fetcher=lambda url: rss, now=now)
        assert report.stored == 1 and report.dropped_stale == 1
        assert report.titles == ["Marko Klopets: still inside the window"]


def test_undated_item_is_kept_not_treated_as_stale(workspace: Path) -> None:
    """We can't verify an undated item's age — guessing 'old' is no more honest than 'new'."""
    rss = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item><title>Marko Klopets, no date on this one</title>
    <link>https://news.google.com/rss/articles/undated</link></item>
</channel></rss>
"""
    config = load_config()
    with Storage(config.db_path) as storage:
        person, _ = add_person("Marko Klopets", storage)
        report = fetch_person_news(person, storage, fetcher=lambda url: rss)
        assert report.stored == 1 and report.dropped_stale == 0
        assert storage.list_person_news(person.person_id)[0].published_at is None


def test_naive_pubdate_does_not_crash_the_staleness_comparison(workspace: Path) -> None:
    """Regression: a pubDate with no timezone token parses naive; comparing it against
    the (aware) staleness cutoff used to raise TypeError instead of filtering cleanly."""
    rss = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item><title>Marko Klopets, naive timestamp</title>
    <link>https://news.google.com/rss/articles/naive</link>
    <pubDate>Mon, 01 Jan 2024 00:00:00</pubDate></item>
</channel></rss>
"""
    config = load_config()
    with Storage(config.db_path) as storage:
        person, _ = add_person("Marko Klopets", storage)
        report = fetch_person_news(
            person, storage, fetcher=lambda url: rss, now=datetime(2026, 7, 20, tzinfo=UTC)
        )
        assert report.stored == 0 and report.dropped_stale == 1


def test_all_junk_stores_nothing_but_reports_it(workspace: Path) -> None:
    junk = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item><title>This Supersimple Trick - Allure</title>
    <link>https://news.google.com/rss/articles/j1</link></item>
</channel></rss>
"""
    config = load_config()
    with Storage(config.db_path) as storage:
        person, _ = add_person("Marko Klopets", storage, company="Supersimple")
        report = fetch_person_news(person, storage, fetcher=lambda url: junk)
        assert report.stored == 0 and report.dropped == 1
        assert storage.list_person_news(person.person_id) == []


def test_seen_news_leaves_the_snapshot_and_never_comes_back(workspace: Path) -> None:
    """#549: an acknowledged item is gone now and skipped on every later fetch."""
    config = load_config()
    with Storage(config.db_path) as storage:
        person, _ = add_person("Marko Klopets", storage, company="Supersimple")
        report = fetch_person_news(person, storage, fetcher=lambda url: NEWS_RSS)
        assert report.titles[0] == "Supersimple raises round - TechNews"  # dated, so first
        marked = mark_news_seen(person, report.keys[0], storage)
        assert [item.title for item in marked] == ["Supersimple raises round - TechNews"]
        left = storage.list_person_news(person.person_id)
        assert [item.title for item in left] == ["Marko Klopets on BI - Podcast"]

        again = fetch_person_news(person, storage, fetcher=lambda url: NEWS_RSS)
        assert again.titles == ["Marko Klopets on BI - Podcast"]
        assert again.dropped_seen == 1

        mark_news_seen(person, "all", storage)
        assert storage.list_person_news(person.person_id) == []
        assert fetch_person_news(person, storage, fetcher=lambda url: NEWS_RSS).dropped_seen == 2


def test_seen_news_rejects_bad_numbers_and_marks_nothing(workspace: Path) -> None:
    config = load_config()
    with Storage(config.db_path) as storage:
        person, _ = add_person("Marko Klopets", storage, company="Supersimple")
        with pytest.raises(IngestError, match="fetch it first"):
            mark_news_seen(person, "deadbeef", storage)
        report = fetch_person_news(person, storage, fetcher=lambda url: NEWS_RSS)
        for bad in ("1", "deadbeef", f"{report.keys[0]},deadbeef", ","):
            with pytest.raises(IngestError):
                mark_news_seen(person, bad, storage)
        assert len(storage.list_person_news(person.person_id)) == 2
        assert storage.seen_news_urls(person.person_id) == set()


def test_seen_news_follows_a_merge_and_goes_with_a_delete(workspace: Path) -> None:
    config = load_config()
    with Storage(config.db_path) as storage:
        keep, _ = add_person("Marko K", storage)
        absorb, _ = add_person("Marko Klopets", storage, company="Supersimple")
        fetch_person_news(absorb, storage, fetcher=lambda url: NEWS_RSS)
        mark_news_seen(absorb, "all", storage)
        storage.merge_person(keep.person_id, absorb.person_id)
        assert len(storage.seen_news_urls(keep.person_id)) == 2
        assert storage.seen_news_urls(absorb.person_id) == set()
        storage.delete_person(keep.person_id)
        assert storage.seen_news_urls(keep.person_id) == set()


def test_people_news_tool_marks_seen_without_fetching(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import wingman.application.news as news_module
    from wingman.mcp_server import people_news

    config = load_config()
    with Storage(config.db_path) as storage:
        person, _ = add_person("Marko Klopets", storage, company="Supersimple")
        fetch_person_news(person, storage, fetcher=lambda url: NEWS_RSS)

    def no_fetch(url: str) -> bytes:
        raise AssertionError("marking seen must not fetch")

    monkeypatch.setattr(news_module, "fetch_url", no_fetch)
    podcast = news_key("https://news.google.com/rss/articles/def")
    result = people_news("Marko Klopets", seen=podcast)
    assert "Marked 1 news item(s) for Marko Klopets as seen" in result
    assert "Marko Klopets on BI - Podcast" in result
    assert "Nothing was marked" in people_news("Marko Klopets", seen="2")


def test_a_merge_keeps_an_item_seen_on_either_record_out_of_the_snapshot(
    workspace: Path,
) -> None:
    """Codex on #728: both records hold the same article, seen on one of them."""
    config = load_config()
    with Storage(config.db_path) as storage:
        keep, _ = add_person("Marko K", storage, company="Supersimple")
        absorb, _ = add_person("Marko Klopets", storage, company="Supersimple")
        fetch_person_news(keep, storage, fetcher=lambda url: NEWS_RSS)
        report = fetch_person_news(absorb, storage, fetcher=lambda url: NEWS_RSS)
        mark_news_seen(absorb, report.keys[0], storage)
        storage.merge_person(keep.person_id, absorb.person_id)
        titles = [item.title for item in storage.list_person_news(keep.person_id)]
    assert "Supersimple raises round - TechNews" not in titles
    assert "Marko Klopets on BI - Podcast" in titles


def test_two_marks_in_a_row_each_hit_the_item_named(workspace: Path) -> None:
    """Codex round 2 on #728: a key never shifts when another item is marked."""
    three = NEWS_RSS.replace(
        b"</channel>",
        b"<item><title>Supersimple launches API - Wire</title>"
        b"<link>https://news.google.com/rss/articles/ghi</link></item></channel>",
    )
    config = load_config()
    with Storage(config.db_path) as storage:
        person, _ = add_person("Marko Klopets", storage, company="Supersimple")
        report = fetch_person_news(person, storage, fetcher=lambda url: three)
        assert len(report.keys) == 3
        first, second, third = report.keys
        mark_news_seen(person, first, storage)
        [marked] = mark_news_seen(person, second, storage)
        assert marked.title == report.titles[1]
        left = [news_key(item.url) for item in storage.list_person_news(person.person_id)]
        assert left == [third]
        assert news_key(marked.url) == second


def test_people_news_lists_each_items_date(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#549: the listing says how old each item is, or that it is undated."""
    import wingman.application.news as news_module
    from wingman.mcp_server import people_news

    config = load_config()
    with Storage(config.db_path) as storage:
        add_person("Marko Klopets", storage, company="Supersimple")
    monkeypatch.setattr(news_module, "fetch_url", lambda url: NEWS_RSS)
    listing = people_news("Marko Klopets")
    assert "1. Supersimple raises round - TechNews (2026-07-13)  [" in listing
    assert "2. Marko Klopets on BI - Podcast (undated)  [" in listing
