"""Telemetry (RFC-023): opt-in, local-only, never breaks the command it records."""

import asyncio
import json
from pathlib import Path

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
