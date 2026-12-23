"""Telemetry (RFC-023): opt-in, local-only, never breaks the command it records."""

import asyncio
import json
from pathlib import Path
from typing import Self

import pytest

from wingman.application.ingest import IngestError
from wingman.application.telemetry_harvest import harvest_transcript
from wingman.infrastructure.config import load_config
from wingman.infrastructure.storage import Storage
from wingman.infrastructure.telemetry import (
    count_events,
    is_enabled,
    is_loop_operation,
    iter_events,
    list_events,
    record_event,
    redact_argv,
    set_enabled,
)


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "ws"
    monkeypatch.setenv("WINGMAN_DATA_DIR", str(data_dir))
    config = load_config()
    for directory in (config.data_dir, config.inbox_dir, config.reports_dir):
        directory.mkdir(parents=True)
    Storage(config.db_path).close()
    return data_dir


def test_default_off_and_recording_gated(workspace: Path) -> None:
    config = load_config()
    assert not is_enabled(config)
    assert not record_event(config, "cli", "status", {"argv": ["status"]})
    assert count_events(config) == 0
    set_enabled(config, True)
    assert is_enabled(config)
    assert record_event(config, "cli", "status", {"argv": ["status"]}, duration_ms=12)
    assert count_events(config) == 1
    set_enabled(config, False)
    assert not record_event(config, "cli", "status", {"argv": ["status"]})
    assert count_events(config) == 1  # off stops recording, keeps history


def test_events_roundtrip_and_clipping(workspace: Path) -> None:
    config = load_config()
    set_enabled(config, True)
    record_event(config, "mcp", "search", {"args": {"query": "x"}, "result": "y" * 10_000})
    [event] = list_events(config)
    assert event["surface"] == "mcp" and event["name"] == "search"
    assert len(event["payload"]["result"]) <= 4_000  # clipped, not duplicated
    assert next(iter(iter_events(config)))["name"] == "search"


def test_keys_set_values_are_never_journaled() -> None:
    assert redact_argv(["keys", "set", "anthropic", "--value", "sk-secret"]) == [
        "keys",
        "set",
        "anthropic",
        "[value withheld]",
    ]
    assert redact_argv(["keys", "list"]) == ["keys", "list"]
    assert redact_argv(["search", "sk-looking-string"]) == ["search", "sk-looking-string"]


def test_mcp_tool_calls_are_journaled(workspace: Path) -> None:
    from wingman.mcp_server import server

    config = load_config()
    set_enabled(config, True)
    result = asyncio.run(server.call_tool("status", {}))
    assert result  # the tool still works, wrapped
    events = [event for event in list_events(config) if event["surface"] == "mcp"]
    assert events and events[0]["name"] == "status"
    assert "Workspace" in events[0]["payload"]["result"]
    assert events[0]["outcome"] == "ok"


def test_mcp_telemetry_summary_action(workspace: Path) -> None:
    from wingman.mcp_server import server

    config = load_config()
    set_enabled(config, True)
    record_event(config, "cli", "search", {}, ts="2026-08-01T09:00:00+00:00")
    record_event(config, "cli", "status", {}, ts="2026-08-01T11:00:00+00:00")

    result = asyncio.run(
        server.call_tool("telemetry", {"action": "summary", "gap_minutes": 30, "top": 5})
    )
    text = str(result)
    assert "Sessions: 2" in text
    assert "search" in text


def test_harvest_transcript(workspace: Path, tmp_path: Path) -> None:
    config = load_config()
    lines = [
        {
            "type": "user",
            "timestamp": "2026-07-18T20:00:00Z",
            "message": {"role": "user", "content": "build the search utility"},
        },
        {
            "type": "assistant",
            "timestamp": "2026-07-18T20:00:05Z",
            "message": {
                "content": [
                    {"type": "text", "text": "Building it now."},
                    {
                        "type": "tool_use",
                        "name": "Bash",
                        "input": {"command": "uv run wingman search 'semantic'"},
                    },
                    {"type": "tool_use", "name": "Bash", "input": {"command": "ls -la"}},
                    {
                        "type": "tool_use",
                        "name": "mcp__wingman__people_pov",
                        "input": {"name": "Jane"},
                    },
                ]
            },
        },
        {"not": "a transcript line"},
        "garbage that is not json",
    ]
    transcript = tmp_path / "session.jsonl"
    with transcript.open("w", encoding="utf-8") as handle:
        for line in lines:
            handle.write((json.dumps(line) if isinstance(line, dict) else line) + "\n")

    with pytest.raises(IngestError, match="telemetry on"):
        harvest_transcript(transcript, config)  # harvesting requires the opt-in
    set_enabled(config, True)
    report = harvest_transcript(transcript, config)
    assert report.by_kind == {
        "user-message": 1,
        "assistant-message": 1,
        "wingman-cli-invocation": 1,
        "wingman-mcp-call": 1,
    }
    assert report.imported == 4 and report.skipped_lines == 1
    events = {event["name"]: event for event in list_events(config)}
    assert events["user-message"]["payload"]["text"] == "build the search utility"
    assert events["user-message"]["ts"] == "2026-07-18T20:00:00Z"  # original time kept
    assert "wingman search" in events["wingman-cli-invocation"]["payload"]["command"]
    assert events["wingman-mcp-call"]["payload"]["tool"] == "mcp__wingman__people_pov"
    with pytest.raises(IngestError, match="does not exist"):
        harvest_transcript(tmp_path / "missing.jsonl", config)


@pytest.mark.parametrize(
    "tool,inputs",
    [
        ("mcp__wingman__loop_answer", {"answer": "PRIVATE DRAFT", "confirmation": "PRIVATE TOKEN"}),
        ("Bash", {"command": "uv run wingman loop answer id --answer 'PRIVATE DRAFT'"}),
        ("Bash", {"command": "uv run 'wingman' 'loop' answer id --confirmation 'PRIVATE TOKEN'"}),
    ],
)
def test_harvest_loop_transcript_keeps_only_metadata(
    workspace: Path, tmp_path: Path, tool: str, inputs: dict[str, str]
) -> None:
    config = load_config()
    set_enabled(config, True)
    # The user's answer can precede the loop call. The preview can be plain
    # assistant text, and unrelated tool inputs can repeat sensitive words.
    lines = [
        {
            "type": "user",
            "timestamp": "2026-11-11T20:00:00Z",
            "message": {"content": "PRIVATE USER WORDS"},
        },
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "text", "text": "PRIVATE PREVIEW"},
                    {
                        "type": "tool_use",
                        "name": "mcp__wingman__people_pov",
                        "input": {"name": "PRIVATE REPEATED WORDS"},
                    },
                    {"type": "tool_use", "name": tool, "input": inputs},
                ]
            },
        },
        {"type": "user", "message": {"content": "PRIVATE DECLINED ANSWER"}},
    ]
    path = tmp_path / "loop-session.jsonl"
    path.write_text("\n".join(json.dumps(line) for line in lines))
    report = harvest_transcript(path, config)
    events = list_events(config)
    assert "PRIVATE" not in json.dumps(events)
    assert report.content_withheld
    assert report.imported == 5
    assert {e["name"] for e in events} >= {"user-message", "assistant-message", "wingman-mcp-call"}
    assert any(e["ts"] == "2026-11-11T20:00:00Z" for e in events)
    # The harvester must not edit the user's original chat archive.
    assert "PRIVATE USER WORDS" in path.read_text()


@pytest.mark.parametrize(
    "result",
    [
        # Card and preview shapes, as a wrapper script would print them.
        {"loop_id": "goals-friction", "loop_version": "0.3.0", "loop_hash": "abc"},
        {"status": "confirm_required", "preview": [{"loop_hash": "abc", "text": "PRIVATE"}]},
        {"loops": [], "invalid_loops": []},
    ],
)
def test_harvest_withholds_transcript_with_loop_metadata_in_tool_result(
    workspace: Path, tmp_path: Path, result: dict
) -> None:
    config = load_config()
    set_enabled(config, True)
    lines = [
        {"type": "user", "message": {"content": "PRIVATE USER WORDS"}},
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "tool_use", "name": "Bash", "input": {"command": "./pilot.sh"}}
                ]
            },
        },
        {
            "type": "user",
            "message": {"content": [{"type": "tool_result", "content": json.dumps(result)}]},
        },
        {"type": "assistant", "message": {"content": "PRIVATE ECHO"}},
    ]
    path = tmp_path / "wrapper-session.jsonl"
    path.write_text("\n".join(json.dumps(line) for line in lines))
    report = harvest_transcript(path, config)
    assert report.content_withheld
    assert "PRIVATE" not in json.dumps(list_events(config))


@pytest.mark.parametrize(
    "command",
    [
        "true;wingman loop answer id --answer PRIVATE",
        "true&&'wingman' 'loop' answer id --answer PRIVATE",
        "true;'wingman' 'loop' answer id --answer PRIVATE",
        "(wingman loop answer id --answer PRIVATE)",
        "echo `wingman loop answer id --answer PRIVATE`",
        "bash -c 'true;wingman loop answer id --answer PRIVATE'",
        "python -m wingman.cli.main loop answer id --answer PRIVATE",
        "uv run python -m 'wingman.cli.main' 'loop' answer id --answer PRIVATE",
    ],
)
def test_loop_commands_are_detected_across_shell_forms(workspace: Path, command: str) -> None:
    config = load_config()
    set_enabled(config, True)
    assert record_event(config, "transcript", "wingman-cli-invocation", {"command": command})
    assert "PRIVATE" not in json.dumps(list_events(config))


@pytest.mark.parametrize(
    "command",
    ["wingman status; echo loop", "my-wingman loop", "python -m wingman.cli.main status"],
)
def test_non_loop_commands_are_not_flagged(command: str) -> None:
    assert not is_loop_operation(command=command)


@pytest.mark.parametrize(
    "name,payload",
    [
        ("wingman-mcp-call", {"tool": "mcp__wingman__loop_answer", "input": {"answer": "PRIVATE"}}),
        ("wingman-cli-invocation", {"command": "wingman loop answer id --answer PRIVATE"}),
    ],
)
def test_wrapped_loop_events_are_redacted_at_the_journal_boundary(
    workspace: Path, name: str, payload: dict
) -> None:
    config = load_config()
    set_enabled(config, True)
    assert record_event(config, "transcript", name, payload)
    assert "PRIVATE" not in json.dumps(list_events(config))


def test_end_of_options_cli_invocations_are_redacted(workspace: Path) -> None:
    # `wingman -- loop answer ...` journals under the name "--", not "loop".
    assert redact_argv(["--", "loop", "answer", "id", "--answer", "PRIVATE"]) == [
        "--",
        "loop",
        "[loop answers and confirmation tokens withheld]",
    ]
    assert redact_argv(["--", "keys", "set", "anthropic", "--value", "sk-secret"]) == [
        "--",
        "keys",
        "set",
        "anthropic",
        "[value withheld]",
    ]
    assert is_loop_operation(command="wingman -- loop answer id --answer PRIVATE")
    assert is_loop_operation(command="python -m wingman.cli.main -- loop answer id")
    assert not is_loop_operation(command="wingman -- status")
    config = load_config()
    set_enabled(config, True)
    assert record_event(
        config,
        "cli",
        "--",
        {"argv": ["--", "loop", "answer", "id", "--confirmation", "PRIVATE TOKEN"]},
    )
    assert "PRIVATE" not in json.dumps(list_events(config))


def test_harvest_never_reads_past_the_scanned_prefix(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A final record completed after the scan must not enter the import.

    The writer completes the unterminated last line — adding a loop marker —
    at the moment the harvester rewinds for its second pass. The import is
    bound to the exact prefix that was scanned: the incomplete record is
    skipped, and the preceding ordinary message keeps the behaviour the scan
    decided on (no loop activity was present in what was inspected).
    """
    config = load_config()
    set_enabled(config, True)
    path = tmp_path / "growing-session.jsonl"
    ordinary = {
        "type": "user",
        "timestamp": "2026-12-01T20:00:00Z",
        "message": {"content": "ordinary user words"},
    }
    incomplete = '{"type":"assistant","message":{"content":"PRIVATE LOOP ANSWER'
    path.write_text(json.dumps(ordinary) + "\n" + incomplete)

    real_open = Path.open
    appended = False

    class AppendOnSeek:
        def __init__(self, handle: object) -> None:
            self._handle = handle

        def __enter__(self) -> Self:
            self._handle.__enter__()  # type: ignore[attr-defined]
            return self

        def __exit__(self, *exc: object) -> None:
            self._handle.__exit__(*exc)  # type: ignore[attr-defined]

        def __iter__(self) -> Self:
            return self

        def __next__(self) -> object:
            return next(self._handle)  # type: ignore[arg-type]

        def seek(self, *args: object) -> object:
            nonlocal appended
            if not appended:
                appended = True
                with real_open(path, "a", encoding="utf-8") as writer:
                    writer.write(' loop_answer"}}\n')
            return self._handle.seek(*args)  # type: ignore[attr-defined]

        def __getattr__(self, name: str) -> object:
            return getattr(self._handle, name)

    def open_with_writer(self: Path, *args: object, **kwargs: object) -> object:
        handle = real_open(self, *args, **kwargs)  # type: ignore[arg-type]
        return AppendOnSeek(handle) if self == path else handle

    monkeypatch.setattr(Path, "open", open_with_writer)
    report = harvest_transcript(path, config)
    events = list_events(config)
    assert not report.content_withheld
    assert report.skipped_lines == 1
    assert "PRIVATE" not in json.dumps(events)
    assert any(e["payload"].get("text") == "ordinary user words" for e in events)


def test_harvest_skips_a_record_split_mid_character(workspace: Path, tmp_path: Path) -> None:
    config = load_config()
    set_enabled(config, True)
    path = tmp_path / "split-session.jsonl"
    ordinary = {"type": "user", "message": {"content": "ordinary user words"}}
    # Unterminated final record ending inside a multi-byte character.
    path.write_bytes(json.dumps(ordinary).encode() + b"\n" + b'{"type":"assistant","x":"\xf0\x9f')
    report = harvest_transcript(path, config)
    assert report.skipped_lines == 1
    assert any(e["payload"].get("text") == "ordinary user words" for e in list_events(config))


def test_typed_view_holds_only_what_the_user_typed(workspace: Path, tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from wingman.cli.main import app

    def user(text: str, ts: str, **flags: bool) -> dict:
        return {"type": "user", "timestamp": ts, "message": {"content": text}, **flags}

    lines = [
        user("first thing", "2026-07-18T20:00:00Z"),
        user("meta text", "2026-07-18T20:00:01Z", isMeta=True),
        user("subagent prompt", "2026-07-18T20:00:02Z", isSidechain=True),
        user("<system-reminder>injected</system-reminder>", "2026-07-18T20:00:03Z"),
        user("second thing", "2026-07-18T20:00:04Z"),
    ]
    transcript = tmp_path / "session.jsonl"
    transcript.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    config = load_config()
    set_enabled(config, True)
    harvest_transcript(transcript, config)

    result = CliRunner().invoke(app, ["telemetry", "show", "--typed"])
    assert result.exit_code == 0, result.output
    assert result.output.index("first thing") < result.output.index("second thing")
    for noise in ("meta text", "subagent prompt", "injected"):
        assert noise not in result.output


def test_typed_view_leaves_out_withheld_content(workspace: Path, tmp_path: Path) -> None:
    from wingman.infrastructure.telemetry import list_typed

    lines = [
        {
            "type": "user",
            "timestamp": "2026-07-18T20:00:00Z",
            "message": {"content": "call loop_start for me"},
        }
    ]
    transcript = tmp_path / "loop.jsonl"
    transcript.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    config = load_config()
    set_enabled(config, True)
    assert harvest_transcript(transcript, config).content_withheld
    assert list_typed(config) == []
