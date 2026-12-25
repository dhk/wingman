"""Connecting Wispr Flow from the signed-in setup page (RFC-094)."""

import json
import stat
import tarfile
import urllib.parse
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from test_oauth_browser import _csrf, _sign_in, _world

from wingman.application.backup import create_backup
from wingman.infrastructure import wispr_auth
from wingman.infrastructure.config import ENV_DATA_DIR, Config, load_config
from wingman.infrastructure.storage import Storage
from wingman.infrastructure.tenants import Tenant
from wingman.mcp_server import transcript_sources

CALLBACK = "https://wingman.example.com/setup/wispr/callback"


class Wispr:
    """Stands in for Wispr's three endpoints."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.fail: str = ""

    def __call__(self, path: str, body: bytes, content_type: str) -> bytes:
        if path == self.fail:
            raise wispr_auth.WisprAuthError("Wispr Flow did not accept the request")
        if content_type == "application/json":
            self.calls.append((path, {}))
            return b'{"client_id": "client-1"}'
        fields = dict(urllib.parse.parse_qsl(body.decode()))
        self.calls.append((path, fields))
        return b'{"refresh_token": "refresh-secret", "access_token": "a"}'


@pytest.fixture
def wispr(monkeypatch: pytest.MonkeyPatch) -> Wispr:
    fake = Wispr()
    monkeypatch.setattr(wispr_auth, "_post", fake)
    return fake


def signed_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, Config, str]:
    client, tenant, _ = _world(tmp_path, monkeypatch)
    _sign_in(client)
    config = tenant.config()
    return client, config, _csrf(client.get("/setup/").text)


def start(client: TestClient, csrf: str) -> str:
    response = client.post("/setup/wispr/connect", data={"_csrf": csrf}, follow_redirects=False)
    assert response.status_code == 303
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "Secure" in cookie and "Path=/setup/wispr" in cookie
    query = urllib.parse.parse_qs(urllib.parse.urlparse(response.headers["location"]).query)
    assert query["redirect_uri"] == [CALLBACK]
    assert query["code_challenge_method"] == ["S256"]
    return query["state"][0]


def test_connect_saves_an_owner_only_sign_in_and_disconnect_revokes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wispr: Wispr
) -> None:
    client, config, csrf = signed_in(tmp_path, monkeypatch)
    state = start(client, csrf)
    done = client.get(f"/setup/wispr/callback?code=c1&state={state}", follow_redirects=False)
    assert done.status_code == 303, done.text
    signin = config.data_dir / "wispr-signin" / "signin.json"
    assert json.loads(signin.read_text())["refresh_token"] == "refresh-secret"
    assert stat.S_IMODE(signin.stat().st_mode) == 0o600
    assert wispr.calls[-1][1]["code_verifier"]

    page = client.get("/setup/").text
    assert "Connected on" in page and "refresh-secret" not in page

    client.post("/setup/wispr/disconnect", data={"_csrf": _csrf(page)}, follow_redirects=False)
    assert not signin.exists()
    assert wispr.calls[-1] == (
        "/oauth2/revoke",
        {"token": "refresh-secret", "token_type_hint": "refresh_token", "client_id": "client-1"},
    )


def test_another_browser_cannot_finish_someone_elses_sign_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wispr: Wispr
) -> None:
    client, config, csrf = signed_in(tmp_path, monkeypatch)
    state = start(client, csrf)
    victim = TestClient(client.app, base_url="https://wingman.example.com")
    refused = victim.get(f"/setup/wispr/callback?code=theirs&state={state}")
    assert refused.status_code == 400
    assert wispr_auth.connected_since(config) is None
    assert all(path != "/oauth2/token" for path, _ in wispr.calls)


@pytest.mark.parametrize(
    "query",
    ["code=c1&state=wrong", "state={state}&error=access_denied", "code=c1&state={state}&iss=x"],
)
def test_a_bad_reply_saves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wispr: Wispr, query: str
) -> None:
    client, config, csrf = signed_in(tmp_path, monkeypatch)
    state = start(client, csrf)
    refused = client.get(f"/setup/wispr/callback?{query.format(state=state)}")
    assert refused.status_code == 400
    assert wispr_auth.connected_since(config) is None


def test_connect_needs_a_sign_in_and_the_form_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wispr: Wispr
) -> None:
    client, _config, _ = signed_in(tmp_path, monkeypatch)
    assert client.post("/setup/wispr/connect", data={"_csrf": "nope"}).status_code == 403
    stranger = TestClient(client.app, base_url="https://wingman.example.com")
    assert stranger.post("/setup/wispr/connect", data={}).status_code == 401
    assert wispr.calls == []


def test_disconnect_says_when_wispr_did_not_confirm(tmp_path: Path, wispr: Wispr) -> None:
    config = Tenant(slug="t", data_dir=tmp_path).config()
    wispr_auth.save_signin(config, "client-1", "refresh-secret")
    wispr.fail = "/oauth2/revoke"
    assert "did not confirm" in wispr_auth.disconnect(config)
    assert wispr_auth.connected_since(config) is None


def test_backups_leave_the_sign_in_out(tmp_path: Path) -> None:
    config = Tenant(slug="t", data_dir=tmp_path / "ws").config()
    config.data_dir.mkdir()
    Storage(config.db_path).close()
    wispr_auth.save_signin(config, "client-1", "refresh-secret")
    report = create_backup(config, tmp_path / "backups")
    with tarfile.open(report.path) as archive:
        assert not [name for name in archive.getnames() if "wispr-signin" in name]


def test_the_tool_revokes_only_when_confirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wispr: Wispr
) -> None:
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path / "ws"))
    config = load_config()
    config.data_dir.mkdir(parents=True)
    Storage(config.db_path).close()
    wispr_auth.save_signin(config, "client-1", "refresh-secret")

    preview = transcript_sources(action="disconnect")
    assert "confirmed=true" in preview
    assert wispr_auth.connected_since(config) and wispr.calls == []

    assert "disconnected" in transcript_sources(action="disconnect", confirmed=True)
    assert wispr_auth.connected_since(config) is None


def test_the_page_says_when_wispr_did_not_confirm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wispr: Wispr
) -> None:
    client, config, csrf = signed_in(tmp_path, monkeypatch)
    wispr_auth.save_signin(config, "client-1", "refresh-secret")
    wispr.fail = "/oauth2/revoke"
    page = client.post("/setup/wispr/disconnect", data={"_csrf": csrf})
    assert "Remove Wingman from your connections" in page.text
