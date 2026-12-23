"""A key that exists is not a key that works (#528).

Every test here drives a real 'get_provider(...).complete' call whose
transport raises exactly what Anthropic returned on 2026-09-04, then asks the
read-only surfaces what they now report. No test makes a network call.

Each runs twice: through OpenRouter, the default route for every class (#669),
and through the dormant direct Anthropic fallback. Both must keep the record,
or a workspace on one of them is told it is healthy when it is not.
"""

import io
import json
import urllib.error
from datetime import UTC, datetime
from pathlib import Path

import anthropic
import httpx
import pytest

from wingman.application.completeness import compute_completeness
from wingman.infrastructure.config import ENV_DATA_DIR, load_config
from wingman.infrastructure.model_health import health_path
from wingman.infrastructure.storage import Storage
from wingman.mcp_server import status
from wingman.providers.base import CapabilityClass, ModelRequest, ProviderError
from wingman.providers.router import DEFAULT_MODELS_TOML, get_provider, model_rejection

# The wording Anthropic returned on 2026-09-04. The reset date is moved far
# out: the real one (2026-10-01) has passed, and a record past its reset
# correctly reports nothing, so the original date turned this whole file
# into a test of the calendar. Expiry has its own test, with its own clock.
USAGE_LIMIT = (
    "You have reached your specified API usage limits. "
    "You will regain access on 2099-10-01 at 00:00 UTC."
)


ENV_KEYS = {"openrouter": "OPENROUTER_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
OVER_BUDGET_KEY = "sk-over-budget"


@pytest.fixture(params=["openrouter", "anthropic"])
def provider_name(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider_name: str) -> Path:
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path / "ws"))
    for env_key in ENV_KEYS.values():
        monkeypatch.delenv(env_key, raising=False)
    monkeypatch.setenv(ENV_KEYS[provider_name], OVER_BUDGET_KEY)
    config = load_config()
    for directory in (config.data_dir, config.inbox_dir, config.reports_dir):
        directory.mkdir(parents=True)
    models = DEFAULT_MODELS_TOML.replace(
        'provider = "openrouter"\n', f'provider = "{provider_name}"\n'
    )
    config.models_config_path.write_text(models, encoding="utf-8")
    Storage(config.db_path).close()
    return config.data_dir


def _anthropic_error(status_code: int, message: str) -> anthropic.APIStatusError:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    body = {"type": "error", "error": {"type": "invalid_request_error", "message": message}}
    response = httpx.Response(status_code, request=request, json=body)
    cls = {
        400: anthropic.BadRequestError,
        401: anthropic.AuthenticationError,
        429: anthropic.RateLimitError,
        529: anthropic.InternalServerError,
    }[status_code]
    return cls(f"Error code: {status_code} - {body}", response=response, body=body)


def _openrouter_error(status_code: int, message: str) -> urllib.error.HTTPError:
    body = json.dumps({"error": {"code": status_code, "message": message}}).encode("utf-8")
    return urllib.error.HTTPError(
        "https://openrouter.ai/api/v1/chat/completions",
        status_code,
        "refused",
        None,  # type: ignore[arg-type]
        io.BytesIO(body),
    )


def _call(monkeypatch: pytest.MonkeyPatch, refusal: tuple[int, str] | None) -> None:
    """One model call through the router, the way every tool makes one."""
    provider = get_provider(CapabilityClass.EXTRACT_FAST, load_config())

    def fake_create(**_: object) -> object:
        if refusal is not None:
            raise _anthropic_error(*refusal)
        usage = type("Usage", (), {"input_tokens": 1, "output_tokens": 1})()
        block = type("Block", (), {"type": "text", "text": "ok"})()
        return type(
            "Message",
            (),
            {"stop_reason": "end_turn", "content": [block], "model": "m", "usage": usage},
        )()

    def fake_urlopen(*_: object, **__: object) -> io.BytesIO:
        if refusal is not None:
            raise _openrouter_error(*refusal)
        body = {"model": "m", "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}
        return io.BytesIO(json.dumps(body).encode("utf-8"))

    # Only the configured provider's transport is ever reached.
    with monkeypatch.context() as patched:
        patched.setattr("urllib.request.urlopen", fake_urlopen)
        if hasattr(provider, "_client"):
            patched.setattr(provider._client.messages, "create", fake_create)  # type: ignore[attr-defined]
        if refusal is None:
            provider.complete(ModelRequest(system="s", prompt="p"))
        else:
            with pytest.raises(ProviderError):
                provider.complete(ModelRequest(system="s", prompt="p"))


def test_an_over_budget_key_is_reported_with_the_providers_reason_and_reset(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reported case: a key present, a 400 usage-limit refusal, and a
    'status' that listed seven healthy counts and nothing else."""
    assert "Model calls" not in status()

    _call(monkeypatch, (400, USAGE_LIMIT))

    reported = status()
    assert "Model calls: UNAVAILABLE" in reported
    assert "usage limits" in reported
    assert "access returns 2099-10-01 00:00 UTC" in reported
    # The counts are still true and still shown.
    assert "Source records: 0" in reported


def test_status_and_completeness_agree(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = load_config()
    with Storage(config.db_path) as storage:
        assert compute_completeness(storage, config).inference_available

    _call(monkeypatch, (400, USAGE_LIMIT))

    with Storage(config.db_path) as storage:
        report = compute_completeness(storage, config)
    assert not report.inference_available
    assert report.inference_refused is not None
    assert "usage limits" in report.inference_refused
    assert "Model calls: UNAVAILABLE" in status()


@pytest.mark.parametrize("status_code", [429, 529])
def test_a_transient_error_latches_nothing(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, status_code: int
) -> None:
    _call(monkeypatch, (status_code, "rate limited / overloaded"))

    assert "Model calls" not in status()
    assert not health_path(workspace).exists()


def test_an_ordinary_bad_request_latches_nothing(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 400 is usually the request's own fault and says nothing about the
    next call; only the account-level wording counts."""
    _call(monkeypatch, (400, "prompt is too long: 250000 tokens > 200000 maximum"))

    assert "Model calls" not in status()


def test_a_revoked_key_is_reported(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _call(monkeypatch, (401, "invalid x-api-key"))

    reported = status()
    assert "Model calls: UNAVAILABLE" in reported
    assert "401" in reported


def test_the_next_successful_call_clears_it(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _call(monkeypatch, (400, USAGE_LIMIT))
    assert "Model calls: UNAVAILABLE" in status()

    _call(monkeypatch, None)

    assert "Model calls" not in status()


def test_a_new_key_is_not_reported_as_refused(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, provider_name: str
) -> None:
    _call(monkeypatch, (400, USAGE_LIMIT))

    monkeypatch.setenv(ENV_KEYS[provider_name], "sk-a-fresh-one")

    assert "Model calls" not in status()


def test_the_record_expires_at_the_providers_reset(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, provider_name: str
) -> None:
    from wingman.infrastructure.model_health import current_rejection

    _call(monkeypatch, (400, USAGE_LIMIT))
    path = health_path(workspace)
    key = OVER_BUDGET_KEY

    assert current_rejection(path, provider_name, key, now=datetime(2099, 9, 30, tzinfo=UTC))
    assert (
        current_rejection(path, provider_name, key, now=datetime(2099, 10, 1, tzinfo=UTC)) is None
    )


def test_status_makes_no_model_call(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _call(monkeypatch, (400, USAGE_LIMIT))

    def forbidden(*_: object, **__: object) -> None:
        raise AssertionError("status must not call a model")

    monkeypatch.setattr(anthropic.resources.Messages, "create", forbidden)
    monkeypatch.setattr("urllib.request.urlopen", forbidden)
    assert "Model calls: UNAVAILABLE" in status()
    assert model_rejection(load_config()) is not None


def test_a_corrupt_record_invents_no_outage(workspace: Path) -> None:
    health_path(workspace).write_text("{not json", encoding="utf-8")

    assert "Model calls" not in status()
