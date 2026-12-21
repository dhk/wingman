"""Per-user OpenRouter key minting (#669)."""

from __future__ import annotations

import io
import json

import pytest

from wingman.infrastructure.openrouter_provisioning import ProvisioningError, mint_key


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


def test_mint_key_sends_limit_and_returns_secret_and_hash():
    seen = {}

    def opener(request, timeout=None):  # noqa: ARG001
        seen["url"] = request.full_url
        seen["auth"] = request.get_header("Authorization")
        seen["body"] = json.loads(request.data.decode("utf-8"))
        return _Response(
            json.dumps({"key": "sk-or-v1-minted", "data": {"hash": "abc123"}}).encode()
        )

    minted = mint_key("mgmt-key", name="wingman-runa", limit_usd=10.0, opener=opener)
    assert minted.key == "sk-or-v1-minted"
    assert minted.key_hash == "abc123"
    assert seen["url"] == "https://openrouter.ai/api/v1/keys"
    assert seen["auth"] == "Bearer mgmt-key"
    assert seen["body"] == {"name": "wingman-runa", "limit": 10.0, "limit_reset": "monthly"}


def test_mint_key_refuses_non_positive_limit_without_calling():
    def opener(*a, **k):  # noqa: ARG001
        raise AssertionError("must not call OpenRouter")

    with pytest.raises(ProvisioningError, match="positive"):
        mint_key("mgmt", name="x", limit_usd=0, opener=opener)


def test_mint_key_unexpected_shape_is_a_clean_error():
    def opener(request, timeout=None):  # noqa: ARG001
        return _Response(json.dumps({"nope": True}).encode())

    with pytest.raises(ProvisioningError, match="unexpected shape"):
        mint_key("mgmt", name="x", limit_usd=5, opener=opener)
