"""CLI parity for the three loop tools; output is the same structured card."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated

import typer

from wingman.application.loop_tools import run_loop_tool

loop_app = typer.Typer(help="Version-pinned, resumable interview loops.")


def _print(result: str) -> None:
    typer.echo(result)
    if json.loads(result).get("status") == "error":
        raise typer.Exit(1)


@loop_app.command("list")
def catalogue() -> None:
    """List promises, durations, sensitivity and tiers."""
    _print(run_loop_tool("list"))


@loop_app.command("start")
def start(loop_id: str = "goals-friction") -> None:
    """Start or resume at the same card."""
    _print(run_loop_tool("start", loop_id=loop_id))


@loop_app.command("answer")
def answer_card(
    session_id: str,
    answer: str = "",
    action: str = "answer",
    choice: Annotated[list[str] | None, typer.Option("--choice")] = None,
    confirmation: str = "",
    confirmation_file: Annotated[
        str,
        typer.Option(
            "--confirmation-file",
            help="Read the confirmation token from this file, or '-' for stdin. "
            "Use for long tokens that exceed OS argument-size limits.",
        ),
    ] = "",
    persona_authored: bool = False,
    owner: str = "user",
) -> None:
    """Preview an answer, then confirm after review.

    --confirmation TOKEN, or --confirmation-file PATH ('-' reads stdin) for
    tokens too long to pass as a command-line argument.
    """
    if confirmation and confirmation_file:
        raise typer.BadParameter("supply only one of --confirmation and --confirmation-file")
    if confirmation_file:
        try:
            confirmation = (
                sys.stdin.read()
                if confirmation_file == "-"
                else Path(confirmation_file).expanduser().read_text(encoding="utf-8")
            ).strip()
        except (OSError, UnicodeDecodeError) as exc:
            raise typer.BadParameter(
                f"cannot read confirmation file: {getattr(exc, 'strerror', None) or exc}"
            ) from None
    _print(
        run_loop_tool(
            "answer",
            session_id=session_id,
            answer=answer,
            action=action,
            choices=choice,
            confirmation=confirmation,
            persona_authored=persona_authored,
            owner=owner,
        )
    )


@loop_app.command("validate")
def validate(path: Path = typer.Argument(..., help="A loop markdown file or directory.")) -> None:
    """Author/CI gate: reject invalid files before they enter the runnable library."""
    from wingman.infrastructure.loop_library import validate_loop_source

    library = validate_loop_source(path.expanduser())
    valid = bool(library.entries) and not library.invalid_loops
    typer.echo(
        json.dumps(
            {
                "valid": valid,
                "accepted": [d.id for d, _, _ in library.entries],
                "invalid_loops": library.invalid_loops,
            },
            ensure_ascii=False,
        )
    )
    if not valid:
        raise typer.Exit(1)
