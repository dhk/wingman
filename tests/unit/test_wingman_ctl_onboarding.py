"""Operator wrappers resolve references and never display full subjects."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

CTL = Path(__file__).resolve().parents[2] / "scripts/wingman-ctl"


@pytest.mark.parametrize("command", ["bind", "approve"])
@pytest.mark.parametrize("answer", ["\n", "y\n"])
@pytest.mark.parametrize("rows", [0, 1, 2])
def test_bind_reference_preflight_confirmation_and_redaction(
    tmp_path: Path, rows: int, answer: str, command: str
) -> None:
    etc = tmp_path / "etc/wingman"
    etc.mkdir(parents=True)
    shared = tmp_path / "shared"
    binary = shared / ".local/bin/wingman"
    binary.parent.mkdir(parents=True)
    (etc / "oauth.env").write_text("WINGMAN_OAUTH_ARGS='--oauth-identities \"/test/map.toml\"'\n")
    log = tmp_path / "calls"
    binary.write_text(
        "#!/bin/sh\n"
        f'echo "$*" >> "{log}"\n'
        'case "$*" in *oauth-pending*)\n'
        + "\n".join(
            'echo "issuer=https://issuer.test subject=synthetic-full-subject-9876 ref=ABCD-1234"'
            for _ in range(rows)
        )
        + '\n;; *) echo "subject=synthetic-full-subject-9876";; esac\n'
    )
    binary.chmod(0o755)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in {
        "getent": f'echo "wingman-shared:x:1:1::{shared}:/bin/bash"',
        "sudo": 'if [ "$1" = "-v" ]; then echo "SUDO_AUTH_READY" >&2; exit 0; fi; [ "$1" = "-n" ] || exit 98; shift; while [ "$1" = "-H" ] || [ "$1" = "-u" ]; do if [ "$1" = "-u" ]; then shift 2; else shift; fi; done; exec "$@"',
    }.items():
        path = bindir / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)
    result = subprocess.run(
        ["bash", str(CTL), command, "ABCD-1234", "person"],
        input=answer,
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "PATH": f"{bindir}:{os.environ['PATH']}",
            "WINGMAN_HOST_ROOT": str(tmp_path),
        },
    )
    assert "synthetic-full-subject" not in result.stdout + result.stderr
    assert "SUDO_AUTH_READY" in result.stderr
    if rows == 1:
        assert result.returncode == 0, result.stderr
        assert "9876" in result.stdout
        assert "[y/N]" in result.stdout
        assert "--preflight" in log.read_text()
        assert sum(
            ("oauth-bind" in line or "oauth-approve" in line)
            for line in log.read_text().splitlines()
        ) == (2 if answer.startswith("y") else 1)
        assert all(
            "oauth-pending" in line or "oauth-bind" in line or "oauth-approve" in line
            for line in log.read_text().splitlines()
        )
    else:
        assert result.returncode != 0
        assert f"{rows} pending rows" in result.stdout + result.stderr


def test_onboarding_help() -> None:
    result = subprocess.run(
        ["bash", str(CTL), "invite", "--help"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0
    assert "--csv" in result.stdout


def test_error_subjects_are_redacted_even_without_subject_label() -> None:
    import runpy

    safe = runpy.run_path(str(CTL.with_name("wingman-oauth-operator.py")))["safe"]
    output = safe("duplicate identity ('https://issuer.test', 'user_SYNTHETICFULLSUBJECT1234')")
    assert "user_SYNTHETICFULLSUBJECT1234" not in output
    assert "1234" in output
    issuer = "https://api.workos.com/user_management/client_synthetic"
    assert safe(issuer) == issuer


@pytest.mark.parametrize(
    ("flags", "flag_first"), [([], False), (["--funded"], False), (["--funded"], True)]
)
def test_invite_forwards_funded_only_when_asked(
    tmp_path: Path, flags: list[str], flag_first: bool
) -> None:
    etc = tmp_path / "etc/wingman"
    etc.mkdir(parents=True)
    (etc / "oauth.env").write_text("WINGMAN_OAUTH_ARGS='--oauth-identities \"/test/map.toml\"'\n")
    log = tmp_path / "calls"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in {
        "getent": f'echo "wingman-shared:x:1:1::{tmp_path}/shared:/bin/bash"',
        # Record what would run as root; execute nothing.
        "sudo": f'[ "$1" = "-v" ] && exit 0; echo "$*" >> "{log}"',
    }.items():
        path = bindir / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    result = subprocess.run(
        [
            "bash",
            str(CTL),
            "invite",
            *(flags if flag_first else []),
            "pat@example.com",
            "pat",
            *([] if flag_first else flags),
        ],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "PATH": f"{bindir}:{os.environ['PATH']}",
            "WINGMAN_HOST_ROOT": str(tmp_path),
        },
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert ("--funded" in log.read_text()) is bool(flags)


@pytest.mark.parametrize(
    ("entry", "notice"),
    [
        ('[[tenant]]\nslug = "person"\nfunded = true\n', "person is FUNDED"),
        ('[[tenant]]\nslug = "person"\n', "person is not funded"),
        (None, "Funding: UNKNOWN"),
    ],
)
def test_approve_shows_funding_before_asking(
    tmp_path: Path, entry: str | None, notice: str
) -> None:
    etc = tmp_path / "etc/wingman"
    etc.mkdir(parents=True)
    (etc / "oauth.env").write_text("WINGMAN_OAUTH_ARGS='--oauth-identities \"/test/map.toml\"'\n")
    if entry is not None:
        (etc / "tenants.toml").write_text(entry)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    row = "issuer=https://issuer.test subject=synthetic-subject-9876 ref=ABCD-1234"
    for name, body in {
        "getent": f'echo "wingman-shared:x:1:1::{tmp_path}/shared:/bin/bash"',
        "sudo": f'[ "$1" = "-v" ] && exit 0; case "$*" in *oauth-pending*) echo "{row}";; esac',
    }.items():
        path = bindir / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    env = {key: value for key, value in os.environ.items() if key != "WINGMAN_TENANT_REGISTRY"}
    result = subprocess.run(
        ["bash", str(CTL), "approve", "ABCD-1234", "person"],
        input="\n",
        capture_output=True,
        text=True,
        check=False,
        env={**env, "PATH": f"{bindir}:{env['PATH']}", "WINGMAN_HOST_ROOT": str(tmp_path)},
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.index(notice) < result.stdout.index("Proceed? [y/N]")
    assert "Cancelled" in result.stdout


def _operator_host(
    tmp_path: Path,
    *,
    oauth_args: str = "--oauth-identities /test/map.toml",
    preflight_fails: bool = False,
    pending_fails: bool = False,
) -> tuple[dict[str, str], Path, Path]:
    """A fake shared host whose sudo records every call and the account it runs as."""
    etc = tmp_path / "etc/wingman"
    etc.mkdir(parents=True)
    (etc / "oauth.env").write_text(f"WINGMAN_OAUTH_ARGS='{oauth_args}'\n")
    shared = tmp_path / "shared"
    binary = shared / ".local/bin/wingman"
    binary.parent.mkdir(parents=True)
    calls = tmp_path / "calls"
    sudo_log = tmp_path / "sudo"
    pending = (
        'echo "lookup failed for subject=synthetic-full-subject-9876" >&2; exit 4'
        if pending_fails
        else 'echo "issuer=https://issuer.test subject=synthetic-full-subject-9876 ref=ABCD-1234"'
    )
    preflight = "exit 5" if preflight_fails else "exit 0"
    binary.write_text(
        "#!/bin/sh\n"
        f'echo "$*" >> "{calls}"\n'
        f'case "$*" in *oauth-pending*) {pending};;\n'
        f"*--preflight*) {preflight};; esac\n"
    )
    binary.chmod(0o755)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in {
        "getent": f'echo "wingman-shared:x:1:1::{shared}:/bin/bash"',
        "sudo": (
            f'echo "$*" >> "{sudo_log}"; [ "$1" = "-v" ] && exit 0; shift; '
            'while [ "$1" = "-H" ] || [ "$1" = "-u" ]; do '
            'if [ "$1" = "-u" ]; then shift 2; else shift; fi; done; exec "$@"'
        ),
    }.items():
        path = bindir / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "WINGMAN_HOST_ROOT": str(tmp_path),
    }
    return env, calls, sudo_log


def _ctl(env: dict[str, str], *words: str, answer: str = "y\n") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(CTL), *words],
        input=answer,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def test_a_failed_preflight_neither_prompts_nor_admits(tmp_path: Path) -> None:
    env, calls, _ = _operator_host(tmp_path, preflight_fails=True)
    result = _ctl(env, "approve", "ABCD-1234", "person")
    assert result.returncode == 1
    assert "[y/N]" not in result.stdout
    assert "oauth-approve" not in calls.read_text()
    assert "Underlying tenant command failed" in result.stderr


def test_eof_at_the_prompt_cancels(tmp_path: Path) -> None:
    env, calls, _ = _operator_host(tmp_path)
    result = _ctl(env, "approve", "ABCD-1234", "person", answer="")
    assert result.returncode == 0
    assert "Cancelled" in result.stdout
    assert "oauth-approve" not in calls.read_text()


@pytest.mark.parametrize(
    ("command", "operation", "runs_as"),
    [
        ("approve", "oauth-approve", "-n "),
        ("bind", "oauth-bind person", "-n -H -u wingman-shared "),
    ],
)
def test_admission_account_and_sudo_reauthentication(
    tmp_path: Path, command: str, operation: str, runs_as: str
) -> None:
    """approve runs as root and bind as the shared account; sudo -v runs again after 'y'."""
    env, _, sudo_log = _operator_host(tmp_path)
    result = _ctl(env, command, "ABCD-1234", "person")
    assert result.returncode == 0, result.stderr
    lines = sudo_log.read_text().splitlines()
    assert lines.count("-v") == 2
    admission = [line for line in lines if operation in line and "--preflight" not in line]
    assert len(admission) == 1
    assert admission[0].startswith(runs_as + str(tmp_path / "shared/.local/bin/wingman"))
    # The second sudo -v comes after the answer and before the admission call.
    assert lines.index("-v", 1) < lines.index(admission[0])


def test_equals_form_of_the_identity_map_setting(tmp_path: Path) -> None:
    env, calls, _ = _operator_host(tmp_path, oauth_args="--oauth-identities=/test/eq-map.toml")
    result = _ctl(env, "pending")
    assert result.returncode == 0, result.stderr
    assert "--identities /test/eq-map.toml" in calls.read_text()


@pytest.mark.parametrize(
    "words",
    [
        ("revoke", "--", "--registry=/evil"),
        ("pending", "--csv", "list.csv"),
        ("approve", "-ABCD", "person"),
    ],
)
def test_loose_arguments_are_rejected_before_anything_runs(
    tmp_path: Path, words: tuple[str, ...]
) -> None:
    env, calls, sudo_log = _operator_host(tmp_path)
    result = _ctl(env, *words)
    assert result.returncode == 2
    assert not calls.exists() and not sudo_log.exists()


def test_a_failed_pending_lookup_shows_its_redacted_reason(tmp_path: Path) -> None:
    env, _, _ = _operator_host(tmp_path, pending_fails=True)
    result = _ctl(env, "approve", "ABCD-1234", "person")
    assert result.returncode == 1
    assert "lookup failed for subject=…9876" in result.stderr
    assert "synthetic-full-subject" not in result.stdout + result.stderr
    assert "Underlying tenant command failed" in result.stderr
    assert "Underlying tenant command failed" not in result.stdout
