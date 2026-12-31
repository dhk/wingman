"""#517: a job page that blocks Wingman says so, and the saved PDF assesses."""

from __future__ import annotations

import base64
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from wingman.application.assess import _read_job, fetch_job_posting
from wingman.application.ingest import IngestError
from wingman.infrastructure.config import load_config
from wingman.infrastructure.fetch import FetchError
from wingman.infrastructure.storage import Storage

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_resume_formats import minimal_pdf  # noqa: E402

URL = "https://jobs.example.com/posting/42"


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("WINGMAN_DATA_DIR", str(tmp_path / "ws"))
    config = load_config()
    for directory in (config.data_dir, config.inbox_dir, config.reports_dir):
        directory.mkdir(parents=True)
    Storage(config.db_path).close()
    return tmp_path


def _refused(status: int):  # type: ignore[no-untyped-def]
    def fetch(url: str) -> bytes:
        raise FetchError(f"could not fetch {url!r} (HTTP Error {status})", status=status)

    return fetch


@pytest.mark.parametrize("status", [401, 403, 429, 503])
def test_a_refusing_site_is_named_with_the_pdf_route(workspace: Path, status: int) -> None:
    with pytest.raises(IngestError) as caught:
        fetch_job_posting(URL, load_config(), fetcher=_refused(status))
    message = str(caught.value)
    assert f"jobs.example.com blocked Wingman from reading this posting (HTTP {status})" in message
    assert "Nothing was assessed" in message
    assert "save the page as a PDF" in message and "assess_job_file" in message


def test_a_missing_page_is_not_called_a_block(workspace: Path) -> None:
    with pytest.raises(IngestError, match="could not fetch the posting") as caught:
        fetch_job_posting(URL, load_config(), fetcher=_refused(404))
    assert "blocked" not in str(caught.value)


def test_a_bot_check_page_is_a_block_not_a_posting(workspace: Path) -> None:
    page = (
        b"<html><body><h1>Just a moment...</h1>"
        b"<p>Checking your browser before accessing jobs.example.com.</p></body></html>"
    )
    with pytest.raises(IngestError, match="a bot check page"):
        fetch_job_posting(URL, load_config(), fetcher=lambda url: page)


def test_a_real_posting_that_mentions_captcha_still_assesses(workspace: Path) -> None:
    body = b"We build CAPTCHA-resistant fraud models in Kafka pipelines at scale. " * 40
    path = fetch_job_posting(
        URL, load_config(), fetcher=lambda url: b"<html><body><p>" + body + b"</p></body></html>"
    )
    assert "CAPTCHA-resistant" in path.read_text(encoding="utf-8")


def test_a_short_real_posting_that_mentions_captcha_still_assesses(workspace: Path) -> None:
    """Codex on #733: a bare 'captcha' in a short posting is not a block."""
    body = (
        b"Security Engineer, Fraud. You will build CAPTCHA integrations and bot "
        b"defenses for our checkout, partner with payments on risk rules, and own "
        b"abuse metrics end to end. Five years in application security or fraud "
        b"engineering, and fluency in Go or Python, are required for this role."
    )
    assert 200 < len(body) < 1500
    path = fetch_job_posting(
        URL, load_config(), fetcher=lambda url: b"<html><body><p>" + body + b"</p></body></html>"
    )
    assert "CAPTCHA integrations" in path.read_text(encoding="utf-8")


def test_a_saved_pdf_posting_reads_as_text(tmp_path: Path) -> None:
    pdf = tmp_path / "posting.pdf"
    pdf.write_bytes(minimal_pdf("Staff Data Engineer, Kafka and dbt"))
    assert "Staff Data Engineer" in _read_job(pdf)


def test_assess_job_file_assesses_the_pdf(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import wingman.mcp_server as mcp

    seen: list[str] = []
    brief = workspace / "brief.md"
    brief.write_text("# Fit brief", encoding="utf-8")

    def fake_assess(job_path, config, storage, extract, assess, force=False):  # type: ignore[no-untyped-def]
        seen.append(_read_job(job_path))
        return SimpleNamespace(brief_md_path=str(brief), filtered=None, filter_note="")

    monkeypatch.setattr(mcp, "assess_job_use_case", fake_assess)
    monkeypatch.setattr(mcp, "get_provider", lambda capability, config: None)
    payload = base64.b64encode(minimal_pdf("Staff Data Engineer, Kafka")).decode()
    assert mcp.assess_job_file(payload, "posting.pdf") == "# Fit brief"
    assert "Staff Data Engineer" in seen[0]


def test_assess_job_file_refuses_other_files_and_keeps_no_failed_upload(
    workspace: Path,
) -> None:
    from wingman.mcp_server import assess_job_file

    payload = base64.b64encode(b"MZ binary").decode()
    assert assess_job_file(payload, "posting.exe").startswith("Nothing was assessed")
    scan = base64.b64encode(minimal_pdf("")).decode()
    result = assess_job_file(scan, "scan.pdf")
    assert result.startswith("Nothing was assessed") and "not kept" in result
    assert not any(load_config().inbox_dir.glob("*scan*"))
