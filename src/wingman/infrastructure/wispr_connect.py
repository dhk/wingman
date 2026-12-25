"""The browser half of connecting Wispr Flow, on the signed-in setup page.

A connection is started by a signed-in form post and can only be finished by
the browser that started it, which holds the state cookie. A link that one
person could start and another approve would put the second person's
recordings in the first person's workspace.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from wingman.infrastructure import wispr_auth
from wingman.infrastructure.config import Config

TTL_SECONDS = 600.0
_MAX_PENDING = 256


@dataclass(frozen=True)
class _Pending:
    config: Config
    client_id: str
    verifier: str
    expires_at: float


class WisprConnect:
    def __init__(self, redirect_uri: str, monotonic: Callable[[], float] = time.monotonic):
        self.redirect_uri = redirect_uri
        self._monotonic = monotonic
        self._pending: dict[str, _Pending] = {}
        self._lock = threading.Lock()

    def _prune(self) -> None:
        now = self._monotonic()
        self._pending = {k: v for k, v in self._pending.items() if v.expires_at > now}

    def begin(self, config: Config) -> tuple[str, str]:
        """The state to set as a cookie, and Wispr's approval address."""
        with self._lock:
            self._prune()
            if len(self._pending) >= _MAX_PENDING:
                raise wispr_auth.WisprAuthError("too many Wispr Flow sign-ins are pending")
        client_id = wispr_auth.register_client(self.redirect_uri)
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
        with self._lock:
            self._pending[state] = _Pending(
                config, client_id, verifier, self._monotonic() + TTL_SECONDS
            )
        url = wispr_auth.authorization_url(client_id, self.redirect_uri, state, verifier)
        return state, url

    def finish(self, state: str, cookie_state: str, code: str, issuer: str) -> None:
        """Save the sign-in in the workspace that began it."""
        if not state or not secrets.compare_digest(state.encode(), cookie_state.encode()):
            raise wispr_auth.WisprAuthError("that sign-in was not started in this browser")
        with self._lock:
            self._prune()
            pending = self._pending.pop(state, None)
        if pending is None:
            raise wispr_auth.WisprAuthError("that sign-in has expired or was already used")
        if issuer and issuer != wispr_auth.ISSUER:
            raise wispr_auth.WisprAuthError("that reply did not come from Wispr Flow")
        if not code:
            raise wispr_auth.WisprAuthError("Wispr Flow did not approve the connection")
        token = wispr_auth.exchange_code(
            pending.client_id, self.redirect_uri, code, pending.verifier
        )
        # A reconnect replaces the old sign-in; do not leave it live at Wispr.
        wispr_auth.disconnect(pending.config)
        wispr_auth.save_signin(pending.config, pending.client_id, token)
