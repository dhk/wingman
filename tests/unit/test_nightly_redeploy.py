"""The nightly shared redeploy (RFC-092): restart only when main has moved."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
HEAD = "765cee816e682c3197d5342fe20e04dbd3643152"


def _exe(path: Path, body: str) -> None:
    path.write_text(f"#!/usr/bin/env bash\n{body}\n")
    path.chmod(0o755)


def _run(
    tmp_path: Path, health: str, branch: str = "main", head: str = HEAD
) -> subprocess.CompletedProcess[str]:
    stubs = tmp_path / "bin"
    stubs.mkdir()
    _exe(stubs / "sudo", 'shift 3; exec "$@"')  # drop '-u <user> -H'
    _exe(
        stubs / "git",
        f'case "$3" in rev-parse) echo {branch};; '
        f"ls-remote) printf '%s\\trefs/heads/main\\n' {head};; esac",
    )
    _exe(stubs / "curl", f"printf '%s' '{health}'")
    shutil.copy(SCRIPTS / "wingman-nightly-redeploy.sh", tmp_path)
    _exe(tmp_path / "wingman-redeploy-shared.sh", "echo REDEPLOYED $WINGMAN_SHARED_CHECKOUT")
    env = {
        **os.environ,
        "PATH": f"{stubs}:{os.environ['PATH']}",
        "WINGMAN_SHARED_CHECKOUT": str(tmp_path),
    }
    return subprocess.run(
        ["bash", str(tmp_path / "wingman-nightly-redeploy.sh")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _health(version: str) -> str:
    return f'{{"service":"wingman","version":"{version}"}}'


def test_current_process_is_not_restarted(tmp_path: Path) -> None:
    result = _run(tmp_path, _health("0.6.1.dev158+g765cee816"))
    assert result.returncode == 0
    assert "REDEPLOYED" not in result.stdout


@pytest.mark.parametrize(
    "health",
    [_health("0.6.1.dev139+g7a76cc6e0"), _health("0.7.0"), ""],
    ids=["stale", "no-commit-in-version", "service-down"],
)
def test_redeploys_when_not_known_current(tmp_path: Path, health: str) -> None:
    result = _run(tmp_path, health)
    assert result.returncode == 0, result.stderr
    assert "REDEPLOYED" in result.stdout


@pytest.mark.parametrize(("branch", "head"), [("feature", HEAD), ("main", "''")])
def test_refuses_without_restarting(tmp_path: Path, branch: str, head: str) -> None:
    result = _run(tmp_path, "", branch=branch, head=head)
    assert result.returncode == 1
    assert "REDEPLOYED" not in result.stdout
    assert "Nothing was restarted" in result.stderr


def test_redeploy_is_given_the_inspected_checkout(tmp_path: Path) -> None:
    result = _run(tmp_path, "")
    assert f"REDEPLOYED {tmp_path}" in result.stdout


@pytest.mark.parametrize("override", [True, False], ids=["override", "default"])
def test_redeploy_pulls_and_installs_the_selected_checkout(tmp_path: Path, override: bool) -> None:
    stubs = tmp_path / "bin"
    stubs.mkdir()
    log = tmp_path / "sudo.log"
    _exe(stubs / "id", "echo 0")
    # Record what would run as the service account, then stop at the restart.
    _exe(stubs / "sudo", f'echo "$*" >> "{log}"; [ "$1" = -iu ]')
    _exe(stubs / "curl", "exit 0")
    env = {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}"}
    env.pop("WINGMAN_SHARED_CHECKOUT", None)
    if override:
        env["WINGMAN_SHARED_CHECKOUT"] = "/srv/wingman"
    subprocess.run(
        ["bash", str(SCRIPTS / "wingman-redeploy-shared.sh")],
        env=env,
        capture_output=True,
        check=False,
    )
    checkout = "/srv/wingman" if override else "~/src/wingman"
    commands = log.read_text()
    assert f"cd {checkout} && git pull --ff-only" in commands
    assert f"{checkout}/scripts/wingman-tool-install.sh {checkout}" in commands


def test_installer_writes_scripts_and_units(tmp_path: Path) -> None:
    stubs = tmp_path / "bin"
    stubs.mkdir()
    _exe(stubs / "systemctl", "exit 0")
    root = tmp_path / "root"
    env = {
        **os.environ,
        "PATH": f"{stubs}:{os.environ['PATH']}",
        "WINGMAN_NIGHTLY_ROOT": str(root),
    }
    subprocess.run(["bash", str(SCRIPTS / "wingman-install-nightly.sh")], env=env, check=True)
    lib = root / "usr/local/lib/wingman"
    for name in ("nightly-redeploy", "redeploy-shared", "register-service"):
        assert os.access(lib / f"wingman-{name}.sh", os.X_OK)
    units = root / "etc/systemd/system"
    service = (units / "wingman-nightly-redeploy.service").read_text()
    assert "ExecStart=/usr/local/lib/wingman/wingman-nightly-redeploy.sh" in service
    timer = (units / "wingman-nightly-redeploy.timer").read_text()
    # The zone is explicit: a bare 04:15 is the host's clock zone, which on a
    # UTC host is the middle of the Pacific evening.
    assert "OnCalendar=*-*-* 04:15 America/Los_Angeles" in timer


def _install(tmp_path: Path, **extra: str) -> subprocess.CompletedProcess[str]:
    stubs = tmp_path / "bin"
    stubs.mkdir(exist_ok=True)
    _exe(stubs / "systemctl", "exit 0")
    _exe(stubs / "visudo", f'echo "$@" >> {tmp_path / "visudo.log"}; exit ${{VISUDO_EXIT:-0}}')
    env = {
        **os.environ,
        "PATH": f"{stubs}:{os.environ['PATH']}",
        "WINGMAN_NIGHTLY_ROOT": str(tmp_path / "root"),
        "SUDO_USER": "",
        **extra,
    }
    return subprocess.run(
        ["bash", str(SCRIPTS / "wingman-install-nightly.sh")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_deploy_user_may_start_only_the_redeploy_unit(tmp_path: Path) -> None:
    result = _install(tmp_path, SUDO_USER="dhk")
    assert result.returncode == 0, result.stderr
    rule_file = tmp_path / "root/etc/sudoers.d/wingman-deploy"
    rule = rule_file.read_text()
    # Exactly one command with exact arguments: sudo refuses any other
    # systemctl call (stop, restart, another unit) under this rule.
    assert rule.count("\n") == 1
    assert rule.startswith("dhk ALL=(root) NOPASSWD: /")
    assert rule.endswith("systemctl start wingman-nightly-redeploy.service\n")
    assert oct(rule_file.stat().st_mode & 0o777) == "0o440"
    assert "-cqf" in (tmp_path / "visudo.log").read_text()


def test_an_explicit_deploy_user_wins_over_the_sudo_caller(tmp_path: Path) -> None:
    result = _install(tmp_path, SUDO_USER="dhk", WINGMAN_DEPLOY_USER="ops")
    assert result.returncode == 0, result.stderr
    rule = (tmp_path / "root/etc/sudoers.d/wingman-deploy").read_text()
    assert rule.startswith("ops ALL=(root) NOPASSWD: ")


@pytest.mark.parametrize("user", ["", "root"])
def test_no_rule_without_a_named_non_root_user(tmp_path: Path, user: str) -> None:
    result = _install(tmp_path, SUDO_USER=user)
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "root/etc/sudoers.d/wingman-deploy").exists()
    assert "skipping the sudoers rule" in result.stdout


@pytest.mark.parametrize(
    "user", ["dhk ALL=(ALL) ALL #", "Bad", "a b", "-x", "ops ALL=(ALL) NOPASSWD: ALL\nsafe"]
)
def test_a_deploy_user_that_is_not_a_plain_name_is_refused(tmp_path: Path, user: str) -> None:
    result = _install(tmp_path, WINGMAN_DEPLOY_USER=user)
    assert result.returncode != 0
    assert not (tmp_path / "root/etc/sudoers.d/wingman-deploy").exists()


def test_a_rule_visudo_rejects_is_not_installed(tmp_path: Path) -> None:
    result = _install(tmp_path, SUDO_USER="dhk", VISUDO_EXIT="1")
    assert result.returncode != 0
    assert "visudo rejected" in result.stderr
    assert not (tmp_path / "root/etc/sudoers.d/wingman-deploy").exists()
