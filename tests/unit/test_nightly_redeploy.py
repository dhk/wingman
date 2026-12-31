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


# --- #701: one nightly job, the operator's checkout, failure notice -------


def _nightly(
    tmp_path: Path, health: str, conf: str = "", operator_rc: int = 0, shared_rc: int = 0
) -> subprocess.CompletedProcess[str]:
    stubs = tmp_path / "bin"
    stubs.mkdir(exist_ok=True)
    _exe(stubs / "sudo", 'shift 3; exec "$@"')
    _exe(
        stubs / "git",
        f'case "$3" in rev-parse) echo main;; '
        f"ls-remote) printf '%s\\trefs/heads/main\\n' {HEAD};; esac",
    )
    _exe(stubs / "curl", f"printf '%s' '{health}'")
    lib = tmp_path / "lib"
    lib.mkdir(exist_ok=True)
    shutil.copy(SCRIPTS / "wingman-nightly-redeploy.sh", lib)
    _exe(lib / "wingman-redeploy-shared.sh", f"echo REDEPLOYED; exit {shared_rc}")
    _exe(lib / "wingman-nightly-operator.sh", f'echo "OPERATOR $1"; exit {operator_rc}')
    (tmp_path / "nightly.env").write_text(conf)
    checkout = tmp_path / "checkout"
    (checkout / "scripts").mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "PATH": f"{stubs}:{os.environ['PATH']}",
        "WINGMAN_SHARED_CHECKOUT": str(checkout),
        "WINGMAN_NIGHTLY_CONF": str(tmp_path / "nightly.env"),
    }
    return subprocess.run(
        ["bash", str(lib / "wingman-nightly-redeploy.sh")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


CURRENT = _health("0.6.1.dev158+g765cee816")
STALE = _health("0.6.1.dev139+g7a76cc6e0")


def test_the_operator_is_updated_even_when_the_shared_process_is_current(tmp_path: Path) -> None:
    result = _nightly(tmp_path, CURRENT, conf="WINGMAN_NIGHTLY_OPERATOR=dhk\n")
    assert result.returncode == 0, result.stderr
    assert "OPERATOR dhk" in result.stdout
    assert "REDEPLOYED" not in result.stdout


def test_no_operator_configured_is_said_not_failed(tmp_path: Path) -> None:
    result = _nightly(tmp_path, CURRENT)
    assert result.returncode == 0
    assert "not updating an operator checkout" in result.stdout


def test_an_operator_failure_still_redeploys_and_fails_the_run(tmp_path: Path) -> None:
    result = _nightly(tmp_path, STALE, conf="WINGMAN_NIGHTLY_OPERATOR=dhk\n", operator_rc=1)
    # The shared process serves every tenant: the operator's own install
    # failing is no reason to leave it stale. The run still fails, so the
    # failure notice fires.
    assert "REDEPLOYED" in result.stdout
    assert result.returncode == 1


def test_a_shared_failure_is_the_exit_status(tmp_path: Path) -> None:
    result = _nightly(tmp_path, STALE, conf="WINGMAN_NIGHTLY_OPERATOR=dhk\n", shared_rc=3)
    assert "OPERATOR dhk" in result.stdout
    assert result.returncode == 3


def test_installed_copies_that_differ_from_the_checkout_are_named(tmp_path: Path) -> None:
    result = _nightly(tmp_path, CURRENT)
    assert result.returncode == 0
    assert "installed copies differ" in result.stderr
    assert "wingman-nightly-redeploy.sh" in result.stderr
    checkout_scripts = tmp_path / "checkout/scripts"
    for name in (
        "wingman-nightly-redeploy.sh",
        "wingman-redeploy-shared.sh",
        "wingman-nightly-operator.sh",
    ):
        shutil.copy(tmp_path / "lib" / name, checkout_scripts / name)
    again = _nightly(tmp_path, CURRENT)
    assert "installed copies differ" not in again.stderr


def test_operator_update_runs_as_the_operator_from_their_repo(tmp_path: Path) -> None:
    stubs = tmp_path / "bin"
    stubs.mkdir()
    log = tmp_path / "calls.log"
    home = tmp_path / "home"
    (home / ".config/wingman").mkdir(parents=True)
    (home / ".config/wingman/wingman.env").write_text("WINGMAN_REPO=/srv/dhk-wingman\n")
    _exe(stubs / "getent", f"echo 'dhk:x:1000:1000::{home}:/bin/bash'")
    _exe(
        stubs / "sudo",
        f'echo "$*" >> {log}; shift 4; case "$*" in *rev-parse\\ --abbrev*) echo main;; esac',
    )
    result = subprocess.run(
        ["bash", str(SCRIPTS / "wingman-nightly-operator.sh"), "dhk"],
        env={**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    calls = log.read_text()
    assert all(line.startswith("-u dhk -H env PATH=") for line in calls.splitlines())
    assert "git -C /srv/dhk-wingman pull --ff-only" in calls
    assert "/srv/dhk-wingman/scripts/wingman-tool-install.sh /srv/dhk-wingman" in calls


def test_a_failed_reinstall_does_not_claim_the_old_install_survived(tmp_path: Path) -> None:
    """Codex on PR 748: the reinstall does not roll back, so after the pull
    the message says the command may now be a new, unverified build."""
    stubs = tmp_path / "bin"
    stubs.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    _exe(stubs / "getent", f"echo 'dhk:x:1000:1000::{home}:/bin/bash'")
    _exe(
        stubs / "sudo",
        'shift 4; case "$*" in *rev-parse\\ --abbrev*) echo main;; '
        "*wingman-tool-install.sh*) exit 1;; esac",
    )
    result = subprocess.run(
        ["bash", str(SCRIPTS / "wingman-nightly-operator.sh"), "dhk"],
        env={**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "reinstall" in result.stderr
    assert "new, unverified build" in result.stderr
    assert "left as it was" not in result.stderr


def test_a_failed_pull_says_the_changelog_edit_was_discarded(tmp_path: Path) -> None:
    """Codex on PR 755: the changelog file is reset before the pull, so a
    failed pull must not claim the checkout was left untouched."""
    stubs = tmp_path / "bin"
    stubs.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    _exe(stubs / "getent", f"echo 'dhk:x:1000:1000::{home}:/bin/bash'")
    _exe(
        stubs / "sudo",
        'shift 4; case "$*" in *rev-parse\\ --abbrev*) echo main;; *pull*) exit 1;; esac',
    )
    result = subprocess.run(
        ["bash", str(SCRIPTS / "wingman-nightly-operator.sh"), "dhk"],
        env={**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "changelog_data.py was discarded first" in result.stderr
    assert "wingman command was left as it was" in result.stderr


@pytest.mark.parametrize("user", ["", "root; rm -rf /", "Bad"])
def test_operator_update_refuses_a_name_that_is_not_plain(tmp_path: Path, user: str) -> None:
    result = subprocess.run(
        ["bash", str(SCRIPTS / "wingman-nightly-operator.sh"), user],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "not a plain account name" in result.stderr


def _notify(tmp_path: Path, conf: str, secrets: str, status: str = "200") -> tuple[int, str, Path]:
    stubs = tmp_path / "bin"
    stubs.mkdir()
    home = tmp_path / "svc"
    (home / ".config/wingman").mkdir(parents=True)
    (home / ".config/wingman/secrets.env").write_text(secrets)
    (tmp_path / "nightly.env").write_text(conf)
    out = tmp_path / "sent"
    out.mkdir()
    _exe(stubs / "getent", f"echo 'wingman-shared:x:999:999::{home}:/bin/false'")
    _exe(stubs / "journalctl", "echo 'ERROR: origin has no main branch. Nothing was restarted.'")
    # Keep what curl was handed: its argv, and the header and body files'
    # contents (they are deleted when the script exits).
    _exe(
        stubs / "curl",
        f'echo "$*" > {out}/argv; '
        'while [ $# -gt 0 ]; do case "$1" in '
        f'-H) case "$2" in @*) cp "${{2#@}}" {out}/headers;; esac; shift;; '
        f'--data-binary) cp "${{2#@}}" {out}/body.json; shift;; esac; shift; done; '
        f"printf '{status}'",
    )
    result = subprocess.run(
        ["bash", str(SCRIPTS / "wingman-nightly-notify.sh")],
        env={
            **os.environ,
            "PATH": f"{stubs}:{os.environ['PATH']}",
            "WINGMAN_NIGHTLY_CONF": str(tmp_path / "nightly.env"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout + result.stderr, out


def test_a_failed_run_creates_a_todoist_task_with_the_shared_token(tmp_path: Path) -> None:
    import json

    rc, output, out = _notify(
        tmp_path,
        conf="",
        secrets='WINGMAN_OPERATOR_TODOIST_TOKEN="tok123"\nWINGMAN_OPERATOR_TODOIST_PROJECT_ID=p9\n',
    )
    assert rc == 0, output
    assert "Todoist task created" in output
    assert (out / "headers").read_text() == "Authorization: Bearer tok123\n"
    # The token never appears on curl's command line, where ps can see it.
    assert "tok123" not in (out / "argv").read_text()
    body = json.loads((out / "body.json").read_text())
    assert body["content"].startswith("Wingman: nightly deploy failed on ")
    assert "origin has no main branch" in body["description"]
    assert body["project_id"] == "p9"
    assert body["due_string"] == "today"


def test_the_nightly_settings_win_over_the_shared_ones(tmp_path: Path) -> None:
    import json

    rc, output, out = _notify(
        tmp_path,
        conf="WINGMAN_NIGHTLY_TODOIST_TOKEN=own\nWINGMAN_NIGHTLY_TODOIST_PROJECT_ID=agentco\n",
        secrets="WINGMAN_OPERATOR_TODOIST_TOKEN=shared\nWINGMAN_OPERATOR_TODOIST_PROJECT_ID=p9\n",
    )
    assert rc == 0, output
    assert (out / "headers").read_text() == "Authorization: Bearer own\n"
    assert json.loads((out / "body.json").read_text())["project_id"] == "agentco"


def test_no_token_is_a_journal_line_not_a_second_failure(tmp_path: Path) -> None:
    rc, output, out = _notify(tmp_path, conf="", secrets="")
    assert rc == 0
    assert "no Todoist token configured" in output
    assert not (out / "argv").exists()


def test_a_refused_notice_is_a_warning_not_a_failure(tmp_path: Path) -> None:
    rc, output, _ = _notify(
        tmp_path, conf="", secrets="WINGMAN_OPERATOR_TODOIST_TOKEN=t\n", status="401"
    )
    assert rc == 0
    assert "Todoist notice failed (HTTP 401)" in output


def test_installer_wires_the_failure_notice_and_writes_settings_once(tmp_path: Path) -> None:
    result = _install(tmp_path, SUDO_USER="dhk")
    assert result.returncode == 0, result.stderr
    units = tmp_path / "root/etc/systemd/system"
    service = (units / "wingman-nightly-redeploy.service").read_text()
    assert "OnFailure=wingman-nightly-redeploy-failed.service" in service
    failed = (units / "wingman-nightly-redeploy-failed.service").read_text()
    assert "ExecStart=/usr/local/lib/wingman/wingman-nightly-notify.sh" in failed
    lib = tmp_path / "root/usr/local/lib/wingman"
    for name in ("nightly-operator", "nightly-notify"):
        assert os.access(lib / f"wingman-{name}.sh", os.X_OK)
    conf = tmp_path / "root/etc/wingman/nightly.env"
    assert "WINGMAN_NIGHTLY_OPERATOR=dhk\n" in conf.read_text()
    conf.write_text("WINGMAN_NIGHTLY_OPERATOR=someone-else\n")
    again = _install(tmp_path, SUDO_USER="dhk")
    assert again.returncode == 0, again.stderr
    assert conf.read_text() == "WINGMAN_NIGHTLY_OPERATOR=someone-else\n"


def test_installer_leaves_an_existing_etc_wingman_mode_alone(tmp_path: Path) -> None:
    etc = tmp_path / "root/etc/wingman"
    etc.mkdir(parents=True)
    etc.chmod(0o750)
    result = _install(tmp_path, SUDO_USER="dhk")
    assert result.returncode == 0, result.stderr
    assert oct(etc.stat().st_mode & 0o777) == "0o750"
    assert oct((etc / "nightly.env").stat().st_mode & 0o777) == "0o600"


def test_installer_creates_etc_wingman_restricted(tmp_path: Path) -> None:
    result = _install(tmp_path, SUDO_USER="dhk")
    assert result.returncode == 0, result.stderr
    assert oct((tmp_path / "root/etc/wingman").stat().st_mode & 0o777) == "0o750"
