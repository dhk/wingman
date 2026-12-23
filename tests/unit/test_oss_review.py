"""scripts/oss_review.py: batching, the deterministic finding gate, and a full run
against a fake OpenAI-compatible server (no network, no real model)."""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
import threading
import urllib.error
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Self

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "oss_review.py"
_spec = importlib.util.spec_from_file_location("oss_review", _SCRIPT)
assert _spec and _spec.loader
oss = importlib.util.module_from_spec(_spec)
sys.modules["oss_review"] = oss
_spec.loader.exec_module(oss)


# --------------------------------------------------------------------------- batching


def test_split_file_cuts_at_top_level_definitions_within_budget() -> None:
    funcs = [f"def f{i}():\n" + "    x = 1\n" * 20 + "\n" for i in range(10)]
    text = "".join(funcs)
    units = oss.split_file("m.py", text, budget_chars=len(funcs[0]) * 3 + 10)
    assert len(units) > 1
    assert "".join(u.text for u in units) == text  # nothing lost, nothing duplicated
    for u in units:
        assert u.chars <= len(funcs[0]) * 3 + 10
        assert u.text.startswith("def f")  # every cut lands on a definition
    assert units[0].start == 1 and units[-1].end == text.count("\n")


def test_render_batch_numbers_lines_from_unit_start() -> None:
    u = oss.Unit("a.py", 41, 42, 99, "x = 1\ny = 2\n")
    rendered = oss.render_batch(oss.Batch(0, [u]), {"a.py": [(42, 42)]})
    assert "=== FILE: a.py (lines 41-42 of 99) ===" in rendered
    assert "41| x = 1" in rendered and "42| y = 2" in rendered
    assert "Changed in this pull request: lines 42-42" in rendered


# --------------------------------------------------------------------------- parsing


@pytest.mark.parametrize(
    "reply",
    [
        '{"findings": []}',
        '<think>hmm {"no": 1}</think>\n{"findings": []}',
        'Here you go:\n```json\n{"findings": []}\n```',
    ],
)
def test_parse_findings_tolerates_reasoning_and_fences(reply: str) -> None:
    assert oss.parse_findings(reply) == []


def test_parse_findings_rejects_reply_without_findings() -> None:
    with pytest.raises(ValueError):
        oss.parse_findings("I could not review this.")
    with pytest.raises(ValueError):
        oss.parse_findings('{"verdict": "ok"}')


# --------------------------------------------------------------------------- the gate

_LINES = ["import os", "", "def run(cmd):", "    os.system(cmd)", "    return 0"]


def _finding(**kw: Any) -> dict[str, Any]:
    base = {
        "file": "a.py",
        "line": 4,
        "severity": "high",
        "category": "security",
        "title": "Shell injection",
        "detail": "cmd reaches a shell",
        "evidence": "os.system(cmd)",
        "suggestion": "use subprocess.run([...])",
        "confidence": 0.9,
    }
    return {**base, **kw}


def test_validate_verifies_relocates_and_flags() -> None:
    lines = [*_LINES, *["pass"] * 20]
    shown = {"a.py": [(1, len(lines))]}
    raw = [
        _finding(),  # evidence at the cited line
        _finding(line=2, title="off by two"),  # model miscounted slightly
        _finding(line=20, title="far off"),  # evidence exists, but far from line 20
        _finding(evidence="eval(user_input)", title="invented"),  # evidence nowhere
    ]
    kept, rejected = oss.validate(raw, shown, {"a.py": lines})
    assert rejected == []
    status = {f["title"]: (f["evidence_status"], f["line"]) for f in kept}
    assert status["Shell injection"] == ("verified", 4)
    assert status["off by two"] == ("verified", 4)
    assert status["far off"] == ("relocated", 4)
    assert status["invented"] == ("unverified", 4)


def test_validate_rejects_files_and_lines_the_model_was_not_shown() -> None:
    shown = {"a.py": [(3, 5)]}
    raw = [_finding(file="secret.py"), _finding(line=1), _finding(line="x")]
    kept, rejected = oss.validate(raw, shown, {"a.py": _LINES})
    assert kept == []
    assert [r["_reason"].split()[0] for r in rejected] == ["file", "line", "line"]


def test_validate_keeps_dotfile_paths_intact() -> None:
    # Regression: lstrip("./") would turn ".github/x.yml" into "github/x.yml".
    shown = {".github/x.yml": [(1, 1)]}
    kept, _ = oss.validate(
        [_finding(file="./.github/x.yml", line=1, evidence="on: push")],
        shown,
        {".github/x.yml": ["on: push"]},
    )
    assert kept and kept[0]["file"] == ".github/x.yml"


def test_validate_normalises_unknown_enums_and_clamps_confidence() -> None:
    kept, _ = oss.validate(
        [_finding(severity="BLOCKER", category="vibes", confidence=7)],
        {"a.py": [(1, 5)]},
        {"a.py": _LINES},
    )
    assert (kept[0]["severity"], kept[0]["category"], kept[0]["confidence"]) == (
        "medium",
        "other",
        1.0,
    )


def test_filter_to_changes_keeps_nearby_and_severe_only() -> None:
    fs = [
        {"file": "a.py", "line": 10, "severity": "low"},
        {"file": "a.py", "line": 90, "severity": "low"},
        {"file": "a.py", "line": 90, "severity": "high"},
    ]
    out = oss.filter_to_changes(fs, {"a.py": [(8, 12)]})
    assert [(f["line"], f["severity"]) for f in out] == [(10, "low"), (90, "high")]


# --------------------------------------------------------------------------- end to end


class _FakeModel:
    """Minimal /chat/completions + /models server with scripted behaviour."""

    def __init__(
        self,
        fail_first: int = 0,
        truncate_to: int | None = None,
        invalid_json: bool = False,
        invalid_cross_json: bool = False,
        cross_findings: list[dict[str, Any]] | None = None,
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_first = fail_first
        self.truncate_to = truncate_to  # report this many prompt tokens, like a cut context
        self.invalid_json = invalid_json  # paid completion, unusable findings JSON
        self.invalid_cross_json = invalid_cross_json
        self.cross_findings = cross_findings
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def do_GET(self) -> None:
                body = {
                    "data": [{"id": "fake/model", "pricing": {"input": "1e-6", "output": "2e-6"}}]
                }
                self._send(200, body)

            def do_POST(self) -> None:
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.calls.append(req)
                if len(outer.calls) <= outer.fail_first:
                    self.send_response(429)
                    self.send_header("Retry-After", "0")
                    self.end_headers()
                    return
                user = req["messages"][1]["content"]
                is_cross = user.startswith("REPOSITORY MAP:")
                findings = []
                if is_cross and outer.cross_findings is not None:
                    findings = outer.cross_findings
                elif "os.system(cmd)" in user:
                    findings = [_finding(file="pkg/a.py", line=4)]
                    findings.append(_finding(file="../../etc/passwd", line=1, title="escape"))
                content = json.dumps({"findings": findings})
                if outer.invalid_json or (is_cross and outer.invalid_cross_json):
                    content = "I reviewed it and it looks fine, trust me."
                chars = sum(len(m["content"]) for m in req["messages"])
                prompt_tokens = outer.truncate_to or chars // 4
                self._send(
                    200,
                    {
                        "model": "fake/model",
                        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": 10},
                    },
                )

            def _send(self, code: int, body: dict[str, Any]) -> None:
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def repo(tmp_path: Path) -> Iterator[Path]:
    def git(*a: str) -> None:
        subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("\n".join(_LINES) + "\n")
    (tmp_path / "pkg" / "b.py").write_text("X = 1\n")
    (tmp_path / "uv.lock").write_text("lock\n")
    (tmp_path / "AGENTS.md").write_text("Rule: no shell=True.\n")
    git("add", ".")
    git("commit", "-q", "-m", "init")
    yield tmp_path


def _run(repo: Path, fake: _FakeModel, *extra: str, cross_cutting: bool = False) -> int:
    base = ["run", "--root", str(repo), "--base-url", fake.url, "--model", "fake/model"]
    flags = [] if cross_cutting else ["--no-cross-cutting"]
    return int(oss.main([*base, "--allow-no-key", *flags, *extra]))


def test_full_run_writes_report_and_reuses_cache(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OSS_REVIEW_API_KEY", raising=False)
    monkeypatch.delenv("AI_GATEWAY_API_KEY", raising=False)
    fake = _FakeModel()
    assert _run(repo, fake) == 0
    assert len(fake.calls) == 1  # both files fit one batch; uv.lock is excluded
    sent = fake.calls[0]
    assert sent["response_format"] == {"type": "json_object"}
    assert "Rule: no shell=True." in sent["messages"][0]["content"]  # AGENTS.md as data
    assert "uv.lock" not in sent["messages"][1]["content"]

    out = json.loads((repo / "reports/oss-review/findings.json").read_text())
    assert [f["evidence_status"] for f in out["findings"]] == ["verified"]
    assert out["rejected"][0]["_reason"] == "file not in the reviewed slice"
    prompt_tokens = out["manifest"]["usage"]["prompt_tokens"]
    assert prompt_tokens > 0 and out["manifest"]["usage"]["completion_tokens"] == 10
    assert out["manifest"]["estimated_cost_usd"] == pytest.approx(prompt_tokens * 1e-6 + 20e-6)
    assert out["manifest"]["batch_warnings"] == []
    report = (repo / "reports/oss-review/report.md").read_text()
    assert "## High (1)" in report and "pkg/a.py:4" in report

    # Unchanged code -> no second paid call.
    assert _run(repo, fake) == 0
    assert len(fake.calls) == 1
    again = json.loads((repo / "reports/oss-review/findings.json").read_text())
    assert again["manifest"]["batches_cached"] == 1


def test_run_retries_rate_limits(repo: Path) -> None:
    fake = _FakeModel(fail_first=2)
    assert _run(repo, fake) == 0
    assert len(fake.calls) == 3


def test_fail_on_threshold_sets_exit_code(repo: Path) -> None:
    assert _run(repo, _FakeModel(), "--fail-on", "high") == 1
    assert _run(repo, _FakeModel(), "--fail-on", "critical", "--no-cache") == 0


def test_diff_mode_reviews_only_changed_files(repo: Path) -> None:
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "feat"], check=True)
    (repo / "pkg" / "b.py").write_text("X = 1\nY = 2\n")
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", "b"], check=True)
    fake = _FakeModel()
    assert _run(repo, fake, "--diff-base", "main") == 0
    user = fake.calls[0]["messages"][1]["content"]
    assert "pkg/b.py" in user and "pkg/a.py" not in user
    assert "Changed in this pull request: lines 2-2" in user


def test_missing_key_sends_nothing(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OSS_REVIEW_API_KEY", raising=False)
    monkeypatch.delenv("AI_GATEWAY_API_KEY", raising=False)
    fake = _FakeModel()
    with pytest.raises(SystemExit, match="Nothing was sent"):
        oss.main(["run", "--root", str(repo), "--base-url", fake.url])
    assert fake.calls == []


def test_max_cost_guard_refuses_before_calling(repo: Path) -> None:
    fake = _FakeModel()
    with pytest.raises(SystemExit, match="exceeds --max-cost"):
        _run(repo, fake, "--max-cost", "0.000001")
    assert fake.calls == []


def test_truncated_prompt_is_flagged_and_not_cached(repo: Path) -> None:
    fake = _FakeModel(truncate_to=50)  # e.g. Ollama's default 4k context on a big batch
    assert _run(repo, fake) == 0
    out = json.loads((repo / "reports/oss-review/findings.json").read_text())
    [warning] = out["manifest"]["batch_warnings"]
    assert "truncated" in warning["warning"]
    assert (
        "may not have been reviewed in full" in (repo / "reports/oss-review/report.md").read_text()
    )
    assert _run(repo, fake) == 0
    assert len(fake.calls) == 2  # not served from cache: the re-run asks again


# ------------------------------------------------------- Copilot review (#654)


def test_select_files_rejects_tracked_symlinks_before_reading(repo: Path) -> None:
    outside = repo.parent / "outside-secret.py"
    outside.write_text("#!/usr/bin/env python3\nSECRET = 1\n")
    (repo / "pkg" / "link.py").symlink_to(outside)
    (repo / "tool").symlink_to(outside)  # extensionless: would pass via shebang
    subprocess.run(
        ["git", "-C", str(repo), "add", "pkg/link.py", "tool"], check=True, capture_output=True
    )
    selected, skipped = oss.select_files(repo, [], oss.DEFAULT_EXCLUDES)
    assert "pkg/link.py" not in selected and "tool" not in selected
    reasons = dict(skipped)
    assert reasons["pkg/link.py"].startswith("symlink")
    assert reasons["tool"].startswith("symlink")


def test_workflow_updates_only_its_own_marked_bot_comment() -> None:
    workflow = (_SCRIPT.parents[1] / ".github" / "workflows" / "oss-review.yml").read_text()
    commands = "\n".join(ln for ln in workflow.splitlines() if not ln.lstrip().startswith("#"))
    assert "--edit-last" not in commands
    assert oss.REPORT_MARKER in workflow
    assert "github-actions[bot]" in workflow
    assert "--method PATCH" in workflow and "issues/comments/" in workflow
    manifest = {
        "model": "m",
        "endpoint_host": "example.test",
        "started_at": "2026-01-01T00:00:00+00:00",
        "files_reviewed": 1,
        "batches_total": 1,
        "batches_cached": 0,
        "mode": "full repository",
        "batches_failed": [],
        "findings_rejected": 0,
    }
    assert oss.render_report(manifest, [], None).startswith(
        oss.REPORT_MARKER + "\n# Open-weight code review"
    )


def _commit_all(repo: Path, message: str) -> None:
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", message], check=True)


def test_deletion_only_hunk_retains_file_with_adjacent_anchor(repo: Path) -> None:
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "feat"], check=True)
    kept = [ln for ln in _LINES if "os.system" not in ln]  # delete the dangerous line only
    (repo / "pkg" / "a.py").write_text("\n".join(kept) + "\n")
    _commit_all(repo, "remove shell call")
    assert oss.changed_lines(repo, "main") == {"pkg/a.py": [(3, 3)]}
    fake = _FakeModel()
    assert _run(repo, fake, "--diff-base", "main") == 0
    user = fake.calls[0]["messages"][1]["content"]
    assert "pkg/a.py" in user and "Changed in this pull request: lines 3-3" in user


def test_deletion_at_top_of_file_anchors_to_first_surviving_line(repo: Path) -> None:
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "feat"], check=True)
    (repo / "pkg" / "a.py").write_text("\n".join(_LINES[1:]) + "\n")
    _commit_all(repo, "drop import")
    assert oss.changed_lines(repo, "main") == {"pkg/a.py": [(1, 1)]}


def test_changed_lines_decodes_quoted_non_ascii_path(repo: Path) -> None:
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "feat"], check=True)
    (repo / "pkg" / "café.py").write_text("import os\nos.system('x')\n")
    subprocess.run(["git", "-C", str(repo), "add", "pkg/café.py"], check=True, capture_output=True)
    _commit_all(repo, "add café")
    assert oss.changed_lines(repo, "main") == {"pkg/café.py": [(1, 2)]}


def _http_400(detail: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "http://x.test/v1/chat/completions", 400, "Bad Request", None, io.BytesIO(detail.encode())
    )


def test_json_mode_fallback_is_applied_only_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    def always_400(req: Any, timeout: float | None = None) -> Any:
        calls.append(json.loads(req.data))
        raise _http_400("response_format is not supported")

    monkeypatch.setattr(oss.urllib.request, "urlopen", always_400)
    client = oss.Client(base_url="http://x.test/v1", api_key="k", model="m")
    with pytest.raises(oss.ModelError):
        client.complete("s", "u")
    assert len(calls) == 2  # one fallback, then the batch fails; no infinite retry
    assert "response_format" in calls[0] and "response_format" not in calls[1]


def test_json_mode_fallback_recovers_when_second_attempt_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    class Resp:
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def read(self) -> bytes:
            payload = {
                "model": "m",
                "choices": [{"message": {"content": '{"findings": []}'}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 4},
            }
            return json.dumps(payload).encode()

    def flaky(req: Any, timeout: float | None = None) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise _http_400("unknown field: response_format")
        return Resp()

    monkeypatch.setattr(oss.urllib.request, "urlopen", flaky)
    client = oss.Client(base_url="http://x.test/v1", api_key="k", model="m")
    resp = client.complete("s", "u")
    assert resp["attempts"] == 2 and resp["usage"]["completion_tokens"] == 4


def test_evidence_relocation_cannot_escape_the_shown_range() -> None:
    lines = [f"x{i} = {i}" for i in range(1, 41)]
    lines[8] = "inside_slice()"
    lines[39] = "only_at_line_40()"
    shown = {"a.py": [(1, 10)]}
    raw = [
        _finding(line=5, evidence="only_at_line_40()", title="escapes slice"),
        _finding(line=1, evidence="inside_slice()", title="relocates inside slice"),
    ]
    kept, rejected = oss.validate(raw, shown, {"a.py": lines})
    assert rejected == []
    status = {f["title"]: (f["evidence_status"], f["line"]) for f in kept}
    assert status["escapes slice"] == ("unverified", 5)  # not relocated to unseen line 40
    assert status["relocates inside slice"] == ("relocated", 9)


def test_cache_key_covers_focus_endpoint_and_generation_settings() -> None:
    unit = oss.Unit("a.py", 1, 2, 2, "x = 1\ny = 2\n")
    batch = oss.Batch(0, [unit])
    plain = oss.render_batch(batch, None)
    focused = oss.render_batch(batch, {"a.py": [(2, 2)]})
    base = oss.Client(base_url="https://a.test/v1", api_key="k1", model="m")
    key = oss.cache_key("system", plain, base)
    assert oss.cache_key("system", focused, base) != key  # changed-line focus
    assert oss.cache_key("system + rules", plain, base) != key
    # The API key is not part of the identity; everything answer-shaping is.
    assert oss.cache_key("system", plain, oss.Client("https://a.test/v1/", "k2", "m")) == key
    for other in (
        oss.Client("https://b.test/v1", "k1", "m"),  # endpoint
        oss.Client("https://a.test/v1", "k1", "other-model"),
        oss.Client("https://a.test/v1", "k1", "m", temperature=0.9),
        oss.Client("https://a.test/v1", "k1", "m", max_tokens=10),
        oss.Client("https://a.test/v1", "k1", "m", json_mode=False),
    ):
        assert oss.cache_key("system", plain, other) != key


def test_validate_whole_file_only_never_claims_a_line_or_verification() -> None:
    shown: dict[str, list[tuple[int, int]]] = {"a.py": []}
    raw = [
        _finding(line=4, title="invented line, real quote"),
        _finding(line=0, evidence="", title="structural"),
        _finding(file="not-in-map.py", line=0, evidence="", title="unknown file"),
    ]
    kept, rejected = oss.validate(raw, shown, {"a.py": _LINES}, whole_file_only=True)
    status = {f["title"]: (f["line"], f["evidence_status"]) for f in kept}
    assert status["invented line, real quote"] == (0, "unverified")  # never 'verified'
    assert status["structural"] == (0, "no-evidence")
    assert [r["title"] for r in rejected] == ["unknown file"]


def test_coverage_derives_reviewed_partial_failed_omitted() -> None:
    def unit(path: str, start: int, end: int) -> Any:
        return oss.Unit(path, start, end, end, "x\n")

    attempted = [
        oss.Batch(0, [unit("a.py", 1, 10), unit("b.py", 1, 5), unit("e.py", 1, 3)]),
        oss.Batch(1, [unit("a.py", 11, 20), unit("c.py", 1, 3)]),
    ]
    omitted = [oss.Batch(2, [unit("b.py", 6, 10), unit("d.py", 1, 3)])]
    cov = oss.coverage(
        ["a.py", "b.py", "c.py", "d.py", "e.py"], attempted, omitted, {0: {}, 1: {"error": "x"}}
    )
    assert cov["files_selected"] == 5 and cov["files_reviewed"] == 1  # only e.py in full
    assert cov["files_partially_reviewed"] == ["a.py", "b.py"]
    assert cov["files_failed"] == ["c.py"] and cov["files_omitted"] == ["d.py"]
    assert {"file": "d.py", "start": 1, "end": 3} in cov["omitted_ranges"]
    assert {"file": "c.py", "start": 1, "end": 3} in cov["failed_ranges"]
    assert (cov["batches_attempted"], cov["batches_completed"], cov["batches_omitted"]) == (
        2,
        1,
        1,
    )


def test_invalid_json_batch_still_counts_usage_and_failed_coverage(repo: Path) -> None:
    fake = _FakeModel(invalid_json=True)
    assert _run(repo, fake) == 2
    out = json.loads((repo / "reports/oss-review/findings.json").read_text())
    manifest = out["manifest"]
    assert manifest["usage"]["completion_tokens"] == 10
    assert manifest["usage"]["prompt_tokens"] > 0
    assert manifest["estimated_cost_usd"] > 0
    assert manifest["batches_failed"][0]["usage"]["completion_tokens"] == 10
    assert manifest["files_reviewed"] == 0
    assert manifest["files_failed"] == ["pkg/a.py", "pkg/b.py"]
    report = (repo / "reports/oss-review/report.md").read_text()
    assert "Reviewed 0 of 2 selected files" in report
    assert "Files in failed batches, not reviewed (2)" in report


def test_cross_cutting_invalid_json_still_counts_usage(repo: Path) -> None:
    fake = _FakeModel(invalid_cross_json=True)
    assert _run(repo, fake, cross_cutting=True) == 2
    manifest = json.loads((repo / "reports/oss-review/findings.json").read_text())["manifest"]
    assert manifest["usage"]["completion_tokens"] == 20  # batch 10 + cross-cutting 10
    [failed] = manifest["batches_failed"]
    assert failed["batch"] == "cross-cutting" and failed["usage"]["completion_tokens"] == 10


def test_cross_cutting_finding_is_line_zero_and_unverified(repo: Path) -> None:
    cross = [_finding(file="pkg/a.py", line=4, title="Structural shell use")]
    fake = _FakeModel(cross_findings=cross)
    assert _run(repo, fake, cross_cutting=True) == 0
    findings = json.loads((repo / "reports/oss-review/findings.json").read_text())["findings"]
    by_batch = {f["batch"]: f for f in findings}
    assert (by_batch[0]["line"], by_batch[0]["evidence_status"]) == (4, "verified")
    assert (by_batch["cross-cutting"]["line"], by_batch["cross-cutting"]["evidence_status"]) == (
        0,
        "unverified",
    )


def test_max_batches_reports_partial_and_omitted_coverage(repo: Path) -> None:
    fake = _FakeModel()
    assert _run(repo, fake, "--batch-tokens", "1", "--max-batches", "1") == 0
    manifest = json.loads((repo / "reports/oss-review/findings.json").read_text())["manifest"]
    assert manifest["files_selected"] == 2 and manifest["files_reviewed"] == 0
    assert manifest["files_partially_reviewed"] == ["pkg/a.py"]
    assert manifest["files_omitted"] == ["pkg/b.py"]
    assert manifest["batches_attempted"] == 1 and manifest["batches_completed"] == 1
    assert manifest["batches_omitted"] > 0
    assert manifest["batches_total"] == 1 + manifest["batches_omitted"]
    report = (repo / "reports/oss-review/report.md").read_text()
    assert "Partially reviewed files (1)" in report
    assert "Omitted files (cut by --max-batches), not reviewed (1)" in report
