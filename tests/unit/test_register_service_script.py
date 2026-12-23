"""Behaviour of scripts/wingman-register-service.sh (#288).

The script is driven end to end against stub ``tailscale`` and
``service-registry`` executables on PATH, because the things worth pinning are
exactly the shell-level ones: which paths it discovers, what it passes to the
helper, and whether it notices when the ledger disagrees with what it declared.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "wingman-register-service.sh"

# One funnel, two paths on wingman's port and one belonging to another service.
FUNNEL = {
    "Web": {
        "lobster.example.ts.net:443": {
            "Handlers": {
                "/": {"Proxy": "http://127.0.0.1:8789"},
                "/alexandria": {"Proxy": "http://127.0.0.1:8797"},
                "/shared": {"Proxy": "http://127.0.0.1:8789"},
            }
        }
    },
    "AllowFunnel": {"lobster.example.ts.net:443": True},
}


def _stub(path: Path, body: str) -> None:
    path.write_text(f"#!/usr/bin/env python3\n{body}", encoding="utf-8")
    path.chmod(0o755)


def _helper(bin_dir: Path, registry: Path, *, honour_every_path: bool = True) -> Path:
    """A stand-in for /usr/local/bin/service-registry.

    Records its argv and maintains just enough of the registry shape for the
    script's own verification step to be meaningful.
    """
    log = bin_dir / "helper.log"
    _stub(
        bin_dir / "service-registry",
        f"""
import json, sys
from pathlib import Path

log = Path({str(log)!r})
registry = Path({str(registry)!r})
honour_every_path = {honour_every_path!r}

argv = sys.argv[1:]
with log.open("a", encoding="utf-8") as handle:
    handle.write(json.dumps(argv) + "\\n")

data = json.loads(registry.read_text()) if registry.exists() else {{"services": {{}}}}
command = next(item for item in argv if item in {{"reserve", "reserve-route"}})
service_id = argv[argv.index(command) + 1]
entry = data["services"].setdefault(service_id, {{"service_id": service_id}})


def value(flag):
    return argv[argv.index(flag) + 1] if flag in argv else None


if command == "reserve":
    entry["endpoint"] = {{
        "protocol": "tcp",
        "address": value("--address"),
        "port": int(value("--port")),
        "allocation": "static",
    }}
    entry["owner"] = value("--owner")
    entry["unit"] = value("--unit")
    entry["source"] = value("--source")
else:
    paths = [argv[i + 1] for i, item in enumerate(argv) if item == "--path"]
    if not honour_every_path:      # a helper predating multi-path support
        paths = paths[-1:]
    routes = [
        {{
            "mode": value("--mode"),
            "host": value("--host"),
            "https_port": int(value("--https-port")),
            "path": path,
            "target": value("--target"),
        }}
        for path in paths
    ]
    entry["routes"] = routes
    entry["route"] = routes[0]

registry.write_text(json.dumps(data, indent=2))
""",
    )
    return log


def _tailscale(bin_dir: Path, payload: object | None) -> None:
    body = (
        "import sys; sys.exit(1)"
        if payload is None
        else f"import json; print(json.dumps({payload!r}))"
    )
    _stub(bin_dir / "tailscale", body)


def _run(bin_dir: Path, registry: Path, **env: str) -> subprocess.CompletedProcess[str]:
    environment = dict(os.environ)
    environment["PATH"] = f"{bin_dir}:{environment['PATH']}"
    environment["WINGMAN_REGISTRY_HELPER"] = str(bin_dir / "service-registry")
    environment["WINGMAN_REGISTRY_PATH"] = str(registry)
    environment.update(env)
    return subprocess.run(
        ["bash", str(SCRIPT)],
        capture_output=True,
        text=True,
        env=environment,
        check=False,
    )


@pytest.fixture
def bin_dir(tmp_path: Path) -> Path:
    path = tmp_path / "bin"
    path.mkdir()
    return path


def test_declares_every_funnel_path_that_points_at_wingmans_port(
    bin_dir: Path, tmp_path: Path
) -> None:
    registry = tmp_path / "registry.json"
    log = _helper(bin_dir, registry)
    _tailscale(bin_dir, FUNNEL)

    result = _run(bin_dir, registry)

    assert result.returncode == 0, result.stderr
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    route_call = next(call for call in calls if "reserve-route" in call)
    declared = [route_call[i + 1] for i, item in enumerate(route_call) if item == "--path"]
    assert declared == ["/", "/shared"]
    # '/alexandria' is on another port and must not be claimed.
    assert "/alexandria" not in declared


def test_a_route_that_proxies_to_a_path_is_reported_not_declared(
    bin_dir: Path, tmp_path: Path
) -> None:
    # The registry holds ONE target per service and `check` requires every
    # declared route to proxy to it exactly. Declaring the RFC 9728 root
    # metadata route (which proxies to a PATH on the port) marked the whole
    # service stale on lobster (2026-10-09), so it is reported instead.
    well_known = "/.well-known/oauth-protected-resource/shared/mcp"
    funnel = json.loads(json.dumps(FUNNEL))
    handlers = funnel["Web"]["lobster.example.ts.net:443"]["Handlers"]
    handlers[well_known] = {"Proxy": f"http://127.0.0.1:8789{well_known}"}
    # A different port that merely starts with the same digits is not ours.
    handlers["/other"] = {"Proxy": "http://127.0.0.1:87890"}
    registry = tmp_path / "registry.json"
    log = _helper(bin_dir, registry)
    _tailscale(bin_dir, funnel)

    result = _run(bin_dir, registry)

    assert result.returncode == 0, result.stderr
    route_call = next(
        json.loads(line) for line in log.read_text().splitlines() if "reserve-route" in line
    )
    declared = [route_call[i + 1] for i, item in enumerate(route_call) if item == "--path"]
    assert declared == ["/", "/shared"]
    assert f"not declared (registry holds one target per service): {well_known}" in (result.stderr)
    assert "/other" not in result.stderr


def test_a_changed_route_set_explains_how_to_redeclare(bin_dir: Path, tmp_path: Path) -> None:
    # The real helper refuses to change an existing route set and has no
    # migrate command; the script must say how to re-declare, not just fail.
    registry = tmp_path / "registry.json"
    helper = bin_dir / "service-registry"
    helper.write_text(
        "#!/usr/bin/env bash\n"
        'for arg in "$@"; do\n'
        '  if [ "$arg" = reserve-route ]; then\n'
        '    echo "service-registry: wingman already has different routes;'
        ' migrate it explicitly" >&2\n'
        "    exit 1\n"
        "  fi\n"
        "done\n"
        "exit 0\n",
        encoding="utf-8",
    )
    helper.chmod(0o755)
    _tailscale(bin_dir, FUNNEL)

    result = _run(bin_dir, registry)

    assert result.returncode == 1
    assert "already has different routes" in result.stderr
    assert "release wingman --yes" in result.stderr


def test_the_endpoint_is_reserved_before_its_route(bin_dir: Path, tmp_path: Path) -> None:
    registry = tmp_path / "registry.json"
    log = _helper(bin_dir, registry)
    _tailscale(bin_dir, FUNNEL)

    assert _run(bin_dir, registry).returncode == 0

    commands = [
        next(item for item in json.loads(line) if item in {"reserve", "reserve-route"})
        for line in log.read_text().splitlines()
    ]
    assert commands == ["reserve", "reserve-route"]


def test_the_health_check_is_declared_under_the_name_health_answers_to(
    bin_dir: Path, tmp_path: Path
) -> None:
    """The registry probe fetches the url and compares its 'service' field
    against the declared name — so these two have to agree, and the pair has
    to be declared together (the helper rejects one without the other).

    This was deliberately left undeclared while /health carried no 'service'
    field, because declaring it then could only ever have reported failure.
    The companion test below is what keeps that from silently regressing.
    """
    registry = tmp_path / "registry.json"
    log = _helper(bin_dir, registry)
    _tailscale(bin_dir, FUNNEL)

    assert _run(bin_dir, registry).returncode == 0

    declared = log.read_text()
    assert "--health-url" in declared
    assert "http://127.0.0.1:8789/health" in declared
    assert "--health-service" in declared
    assert "wingman" in declared


def test_health_answers_to_the_name_the_registry_is_told_to_expect() -> None:
    """The other half of the contract, and the one that would rot silently:
    the script declares a name, and /health has to actually return it. A
    probe comparing 'service' against a name the endpoint never reports
    fails forever while looking like a configuration problem."""
    import json
    import re

    from wingman.webui import HEALTH_SERVICE_NAME

    script = (
        Path(__file__).resolve().parents[2] / "scripts" / "wingman-register-service.sh"
    ).read_text()
    match = re.search(r"--health-service (\S+)", script)
    assert match is not None, "the script no longer declares a health service name"
    assert match.group(1) == HEALTH_SERVICE_NAME

    import asyncio

    from wingman.webui import ui_health

    response = asyncio.run(ui_health(None))  # type: ignore[arg-type]  # unused by the handler
    payload = json.loads(bytes(response.body).decode("utf-8"))

    assert payload["service"] == HEALTH_SERVICE_NAME
    # The fields the redeploy health-poll and 'wingman-ctl hosts' already read.
    assert payload["version"] and payload["started_at"]


def test_falls_back_to_the_configured_path_when_the_funnel_cannot_be_read(
    bin_dir: Path, tmp_path: Path
) -> None:
    registry = tmp_path / "registry.json"
    log = _helper(bin_dir, registry)
    _tailscale(bin_dir, None)

    result = _run(bin_dir, registry, WINGMAN_SHARED_TAILSCALE_PATH="/shared")

    assert result.returncode == 0, result.stderr
    route_call = next(
        call for call in map(json.loads, log.read_text().splitlines()) if "reserve-route" in call
    )
    assert [route_call[i + 1] for i, item in enumerate(route_call) if item == "--path"] == [
        "/shared"
    ]


def test_a_missing_registry_helper_is_skipped_rather_than_fatal(
    bin_dir: Path, tmp_path: Path
) -> None:
    registry = tmp_path / "registry.json"
    _tailscale(bin_dir, FUNNEL)

    result = _run(bin_dir, registry, WINGMAN_REGISTRY_HELPER=str(bin_dir / "absent"))

    # The helper belongs to another tool's pack; wingman must not require it.
    assert result.returncode == 0, result.stderr
    assert "skipping" in result.stdout
    assert not registry.exists()


def test_a_helper_that_records_only_the_last_path_is_caught(bin_dir: Path, tmp_path: Path) -> None:
    registry = tmp_path / "registry.json"
    _helper(bin_dir, registry, honour_every_path=False)
    _tailscale(bin_dir, FUNNEL)

    result = _run(bin_dir, registry)

    # Silently claiming one of two paths is the failure this script exists to
    # end, so it must fail loudly rather than report success.
    assert result.returncode != 0
    assert "does not match what was just declared" in result.stderr
    assert "multi-path" in result.stderr


def test_rerunning_is_idempotent(bin_dir: Path, tmp_path: Path) -> None:
    registry = tmp_path / "registry.json"
    _helper(bin_dir, registry)
    _tailscale(bin_dir, FUNNEL)

    assert _run(bin_dir, registry).returncode == 0
    first = registry.read_text()
    assert _run(bin_dir, registry).returncode == 0

    assert registry.read_text() == first


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck not installed")
def test_shellcheck_is_clean() -> None:
    result = subprocess.run(
        ["shellcheck", str(SCRIPT)], capture_output=True, text=True, check=False
    )

    assert result.returncode == 0, result.stdout


def test_health_reports_the_build_the_process_started_with(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An install without a restart must not change what /health claims (RFC-092)."""
    import asyncio
    import json

    from wingman import version, webui

    monkeypatch.setattr(version, "version", lambda _name: "9.9.9+gfffffffff")
    response = asyncio.run(webui.ui_health(None))  # type: ignore[arg-type]
    assert json.loads(bytes(response.body))["version"] == webui._RUNNING_VERSION
    assert webui._RUNNING_VERSION != "9.9.9+gfffffffff"
