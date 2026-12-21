"""Exercise the actual MCP and CLI entry points, including telemetry wrapping."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from wingman.cli.main import app
from wingman.infrastructure.config import Config
from wingman.infrastructure.storage import Storage
from wingman.mcp_server import loop_answer, loop_list, loop_start


def test_mcp_empty_workspace_preview_confirm_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "empty"
    monkeypatch.setenv("WINGMAN_DATA_DIR", str(ws))
    assert json.loads(loop_list())["loops"][0]["id"] == "goals-friction"
    result = json.loads(loop_start())
    assert result["card"]["id"] == "care"
    sid = result["session_id"]
    preview = json.loads(loop_answer(sid, "Keep the exact wording"))
    with Storage(Config(data_dir=ws, data_dir_source="test").db_path) as storage:
        assert not storage.list_goals_plan("self")
    result = json.loads(loop_answer(sid, action="confirm", confirmation=preview["confirmation"]))
    assert result["saved"][0]["text"] == "Keep the exact wording"
    assert json.loads(loop_start())["card"]["id"] == "hard"
    assert json.loads(loop_answer("nonexistent"))["status"] == "error"


def test_cli_same_three_operations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WINGMAN_DATA_DIR", str(tmp_path / "cli"))
    runner = CliRunner()
    listing = runner.invoke(app, ["loop", "list"])
    assert listing.exit_code == 0, listing.output
    assert json.loads(listing.output)["loops"][0]["id"] == "goals-friction"
    first = runner.invoke(app, ["loop", "start"])
    assert first.exit_code == 0, first.output
    sid = json.loads(first.output)["session_id"]
    preview = runner.invoke(app, ["loop", "answer", sid, "--answer", "Make useful things"])
    assert preview.exit_code == 0, preview.output
    token = json.loads(preview.output)["confirmation"]
    result = runner.invoke(
        app, ["loop", "answer", sid, "--action", "confirm", "--confirmation", token]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["card"]["id"] == "hard"
    invalid = runner.invoke(
        app, ["loop", "answer", sid, "--action", "confirm", "--confirmation", "bad"]
    )
    assert invalid.exit_code == 1


def test_local_authoring_validation_gate(tmp_path: Path) -> None:
    from wingman.infrastructure.loop_library import BUNDLED

    runner = CliRunner()
    result = runner.invoke(app, ["loop", "validate", str(BUNDLED)])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["valid"]
    bad = tmp_path / "broken.md"
    bad.write_text("not a loop")
    result = runner.invoke(app, ["loop", "validate", str(bad)])
    assert result.exit_code == 1, result.output
    result = json.loads(result.output)
    assert not result["valid"]
    assert result["invalid_loops"][0]["filename"] == "broken.md"


def test_cli_confirmation_from_stdin_and_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WINGMAN_DATA_DIR", str(tmp_path / "cli-confirm"))
    runner = CliRunner()
    sid = json.loads(runner.invoke(app, ["loop", "start"]).output)["session_id"]
    preview = runner.invoke(app, ["loop", "answer", sid, "--answer", "Make useful things"])
    token = json.loads(preview.output)["confirmation"]
    result = runner.invoke(
        app,
        ["loop", "answer", sid, "--action", "confirm", "--confirmation-file", "-"],
        input=token + "\n",
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["card"]["id"] == "hard"

    preview = runner.invoke(app, ["loop", "answer", sid, "--answer", "Too many demands"])
    token = json.loads(preview.output)["confirmation"]
    token_file = tmp_path / "confirmation.txt"
    token_file.write_text(token + "\n")
    result = runner.invoke(
        app,
        ["loop", "answer", sid, "--action", "confirm", "--confirmation-file", str(token_file)],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["card"]["id"] == "stuck"

    conflict = runner.invoke(
        app,
        [
            "loop",
            "answer",
            sid,
            "--action",
            "confirm",
            "--confirmation",
            token,
            "--confirmation-file",
            str(token_file),
        ],
    )
    assert conflict.exit_code != 0


def test_cli_confirmation_file_carries_token_over_argv_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wingman.application.loops import answer_loop, start_loop

    ws = tmp_path / "long-token"
    ws.mkdir()
    monkeypatch.setenv("WINGMAN_DATA_DIR", str(ws))
    config = Config(data_dir=ws, data_dir_source="test")
    step = "🙂" * 10_000
    with Storage(config.db_path) as storage:
        sid = start_loop(config, storage)["session_id"]

        for _ in range(8):
            answer_loop(storage, sid, action="skip")
        # The step preview carries the step in the capture, the session step
        # and the answers delta: three copies of a 10,000-emoji answer.
        preview = answer_loop(storage, sid, answer=step)
    token = preview["confirmation"]
    # Over the usual 128 KiB per-argument limit: argv cannot carry this.
    assert len(token.encode()) > 128 * 1024
    token_file = tmp_path / "long-confirmation.txt"
    token_file.write_text(token)
    result = CliRunner().invoke(
        app,
        ["loop", "answer", sid, "--action", "confirm", "--confirmation-file", str(token_file)],
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["card"]["id"] == "commit"
    assert payload["card"]["phase"] == "due"
    assert payload["saved"][0]["text"] == step
