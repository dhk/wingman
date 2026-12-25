"""A person's Wispr Flow sign-in, held by the server (RFC-094).

OAuth authorization code with PKCE, as a public client: there is no client
secret. The refresh token lives in that person's workspace, readable only by
the service account, and is left out of backups. Nothing here logs a token, a
code or Wispr's reply.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from wingman.infrastructure.config import Config

ISSUER = "https://mcp-auth.wisprflow.com"
RESOURCE = "https://api.wisprflow.ai/connect/mcp"
SIGNIN_DIR = "wispr-signin"
_TIMEOUT = 15
NOT_CONFIRMED = (
    "Wingman deleted its copy of the Wispr Flow sign-in, but Wispr did not confirm "
    "revoking it. Remove Wingman from your connections in Wispr Flow."
)


class WisprAuthError(RuntimeError):
    """A safe message: it never carries what Wispr sent."""


def _post(path: str, body: bytes, content_type: str) -> bytes:
    request = urllib.request.Request(
        f"{ISSUER}{path}",
        data=body,
        headers={"Content-Type": content_type, "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT) as response:  # noqa: S310
            reply: bytes = response.read()
            return reply
    except (urllib.error.URLError, TimeoutError, OSError):
        raise WisprAuthError("Wispr Flow did not accept the request") from None


def _post_form(path: str, fields: dict[str, str]) -> bytes:
    body = urllib.parse.urlencode(fields).encode("ascii")
    return _post(path, body, "application/x-www-form-urlencoded")


def _field(reply: bytes, name: str) -> str:
    try:
        value = json.loads(reply)[name]
    except (ValueError, KeyError, TypeError):
        value = None
    if not isinstance(value, str) or not value:
        raise WisprAuthError(f"Wispr Flow sent no {name}")
    return value


def register_client(redirect_uri: str) -> str:
    body = json.dumps(
        {
            "client_name": "Wingman",
            "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }
    ).encode()
    return _field(_post("/oauth2/register", body, "application/json"), "client_id")


def challenge_for(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def authorization_url(client_id: str, redirect_uri: str, state: str, verifier: str) -> str:
    query = urllib.parse.urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid offline_access",
            "state": state,
            "code_challenge": challenge_for(verifier),
            "code_challenge_method": "S256",
            "resource": RESOURCE,
        }
    )
    return f"{ISSUER}/oauth2/authorize?{query}"


def exchange_code(client_id: str, redirect_uri: str, code: str, verifier: str) -> str:
    """The refresh token. The short-lived access token is not kept."""
    reply = _post_form(
        "/oauth2/token",
        {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "code_verifier": verifier,
            "redirect_uri": redirect_uri,
        },
    )
    return _field(reply, "refresh_token")


def _path(config: Config) -> Path:
    return config.data_dir / SIGNIN_DIR / "signin.json"


def _load(config: Config) -> dict[str, Any] | None:
    try:
        record = json.loads(_path(config).read_bytes())
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def connected_since(config: Config) -> str | None:
    """The date of the current sign-in, or None when there is none."""
    record = _load(config)
    return str(record.get("connected_at", ""))[:10] if record else None


def save_signin(config: Config, client_id: str, refresh_token: str) -> None:
    """Replace the sign-in atomically, owner-only from the first byte."""
    path = _path(config)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    record = {
        "client_id": client_id,
        "refresh_token": refresh_token,
        "connected_at": datetime.now(UTC).isoformat(),
    }
    temporary = path.with_suffix(".tmp")
    temporary.unlink(missing_ok=True)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        json.dump(record, handle)
    temporary.replace(path)


def _revoke(record: dict[str, Any]) -> bool:
    try:
        _post_form(
            "/oauth2/revoke",
            {
                "token": str(record.get("refresh_token", "")),
                "token_type_hint": "refresh_token",
                "client_id": str(record.get("client_id", "")),
            },
        )
    except WisprAuthError:
        return False
    return True


def disconnect(config: Config) -> str:
    """Delete the sign-in, and ask Wispr to revoke it."""
    record = _load(config)
    existed = _path(config).exists()
    _path(config).unlink(missing_ok=True)
    if not existed:
        return "Wispr Flow is not connected."
    if record and _revoke(record):
        return "Wispr Flow is disconnected: the sign-in was revoked and deleted."
    return NOT_CONFIRMED
