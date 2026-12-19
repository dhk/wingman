"""Mint per-user OpenRouter keys through the provisioning API (#669).

Dave's direction: all LLM access through OpenRouter, one key per user.
A provisioned key carries its own credit limit, enforced by OpenRouter —
the hard ceiling behind the contribution-at-signup model and the soft
threshold reporting in #667. Minting requires an OpenRouter *management*
key, which is operator-only: it lives in the operator's shell environment
(OPENROUTER_MANAGEMENT_KEY), never in a tenant workspace, never in the
shared process.

This module is the mint call only. When to mint (approval, signup),
revocation on tenant removal, and limit changes are deliberately not
wired yet — see #669's remainder.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

_ENDPOINT = "https://openrouter.ai/api/v1/keys"
_TIMEOUT_SECONDS = 30
LIMIT_RESETS = ("daily", "weekly", "monthly")


class ProvisioningError(Exception):
    """A key could not be minted; nothing was stored anywhere."""


@dataclass(frozen=True)
class ProvisionedKey:
    key: str
    key_hash: str


def mint_key(
    management_key: str,
    *,
    name: str,
    limit_usd: float,
    limit_reset: str | None = "monthly",
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> ProvisionedKey:
    """Create one capped OpenRouter key. The secret is returned once, here.

    'limit_usd' is required and explicit: this code invents no default
    spend allowance for somebody else's money.
    """
    if not management_key.strip():
        raise ProvisioningError("no OpenRouter management key supplied")
    if limit_usd <= 0:
        raise ProvisioningError("limit must be a positive dollar amount")
    if limit_reset is not None and limit_reset not in LIMIT_RESETS:
        raise ProvisioningError(f"limit_reset must be one of {LIMIT_RESETS} or None")

    body: dict[str, Any] = {"name": name, "limit": limit_usd}
    if limit_reset is not None:
        body["limit_reset"] = limit_reset
    request = urllib.request.Request(
        _ENDPOINT,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {management_key.strip()}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with opener(request, timeout=_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise ProvisioningError(
            f"OpenRouter provisioning failed (HTTP {exc.code}): {detail}"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise ProvisioningError(f"could not reach OpenRouter provisioning ({exc})") from exc

    key = payload.get("key")
    key_hash = (payload.get("data") or {}).get("hash")
    if not isinstance(key, str) or not key or not isinstance(key_hash, str) or not key_hash:
        raise ProvisioningError("OpenRouter provisioning returned an unexpected shape")
    return ProvisionedKey(key=key, key_hash=key_hash)
