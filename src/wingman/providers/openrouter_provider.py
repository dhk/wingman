"""OpenRouter adapter (#222; OpenRouter-only routing, #669).

One key reaches every model Wingman routes to, so this is now the default
provider for all capability classes. Web search is NOT part of that: the
'web' plugin is enabled only when 'web_search=True', which the router sets
for exactly one capability class (CapabilityClass.RESEARCH_WEBSEARCH) —
the only class that reaches the open web rather than staying inside
approved/named sources (RFC-015) or user-dropped items (the heap,
#113/RFC-044). Ordinary extraction/synthesis calls must never pay for, or
be grounded by, search results nobody asked for.

Uses OpenRouter's 'web' plugin (Exa-backed), not the newer agentic
'openrouter:web_search' tool-calling surface: a single, bounded
request/response round trip with a fixed max_results cap keeps cost and
behavior predictable, rather than letting a model decide autonomously how
many searches to run and what to spend doing it.

Citations come back from OpenRouter as a separate 'annotations' array
(url_citation entries: url, title, excerpt) — deliberately NOT trusted to
the model to format correctly inline. This provider appends a
deterministic "Sources:" section built straight from that metadata,
using the exact '[title](url)' shape 'application.focus' already uses
for evidence everywhere else in wingman, so downstream parsing (the same
regex kind '_EVIDENCE_URL' already uses) needs no new format to handle.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from time import perf_counter
from typing import Any

from wingman.infrastructure import model_health
from wingman.providers.base import ModelRequest, ModelResponse, ProviderError

_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
_ENV_KEY = "OPENROUTER_API_KEY"
_TIMEOUT_SECONDS = 90
# Public, because a caller has to be able to tell the user what a call will
# cost BEFORE making it (#350's spend gate): the search fee is exactly
# results x price, and neither number should be re-guessed at the call site.
DEFAULT_MAX_RESULTS = 10
# OpenRouter's published web-plugin price, $4 per 1000 results (2026-08).
# Model tokens are charged on top and vary by the configured model.
SEARCH_RESULT_PRICE_USD = 0.004


def _format_sources(annotations: list[dict[str, Any]]) -> str:
    """A deterministic 'Sources:' block from OpenRouter's own citation
    metadata — never left to the model to cite correctly on its own.
    '[title](url)' matches application.focus's existing evidence
    convention exactly, so nothing downstream needs a new format."""
    seen: set[str] = set()
    lines: list[str] = []
    for annotation in annotations:
        if annotation.get("type") != "url_citation":
            continue
        citation = annotation.get("url_citation") or {}
        url = citation.get("url")
        if not url or url in seen:
            continue
        seen.add(url)
        title = citation.get("title") or url
        lines.append(f"- [{title}]({url})")
    if not lines:
        return ""
    return "\n\nSources:\n" + "\n".join(lines)


class OpenRouterProvider:
    """Calls OpenRouter's chat completions API, with the web-search plugin
    enabled only when 'web_search' is set. 'strict', when True, suppresses the 'os.environ' fallback
    even when 'api_key' is empty — the same tenant-isolation shape every
    other provider in wingman uses (RFC-048): a tenant with no key of
    their own must fail loud, never silently inherit whatever key happens
    to be set in a shared process's environment.
    """

    provider_name = "openrouter"

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        max_results: int = DEFAULT_MAX_RESULTS,
        strict: bool = False,
        web_search: bool = False,
        health_path: Path | None = None,
    ) -> None:
        self._model = model
        self._api_key = api_key
        self._max_results = max_results
        self._strict = strict
        self._web_search = web_search
        # Terminal-refusal record (#528), same contract as AnthropicProvider:
        # written on an account-level refusal, cleared by the next success.
        self._health_path = health_path

    def complete(self, request: ModelRequest) -> ModelResponse:
        if self._strict:
            api_key = self._api_key or ""
        else:
            api_key = self._api_key or os.environ.get(_ENV_KEY, "").strip()
        if not api_key:
            raise ProviderError(
                f"no {_ENV_KEY} configured. Export it, set it via Manage → Keys, "
                "or ask whoever runs this Wingman to provision one."
            )

        body: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.prompt},
            ],
            "max_tokens": request.max_tokens,
        }
        if self._web_search:
            body["plugins"] = [{"id": "web", "engine": "exa", "max_results": self._max_results}]
        payload = json.dumps(body).encode("utf-8")
        http_request = urllib.request.Request(
            _ENDPOINT,
            data=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        )
        resolved = api_key
        start = perf_counter()
        try:
            with urllib.request.urlopen(http_request, timeout=_TIMEOUT_SECONDS) as response:  # noqa: S310
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            if self._health_path is not None and model_health.is_terminal(exc.code, detail):
                model_health.record_rejection(
                    self._health_path,
                    provider="openrouter",
                    status_code=exc.code,
                    message=detail or f"OpenRouter API returned {exc.code}",
                    api_key=resolved,
                )
            if exc.code == 401:
                raise ProviderError("OpenRouter rejected the key (invalid or revoked)") from exc
            raise ProviderError(f"OpenRouter API returned {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise ProviderError(f"could not reach the OpenRouter API ({exc})") from exc

        try:
            choice = body["choices"][0]
            message = choice["message"]
            text = message.get("content") or ""
            annotations = message.get("annotations") or []
            usage = body.get("usage") or {}
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"OpenRouter API response had an unexpected shape ({exc})") from exc

        if self._health_path is not None:
            model_health.clear_rejection(self._health_path)
        text = text.rstrip() + _format_sources(annotations)

        return ModelResponse(
            text=text,
            provider="openrouter",
            model=str(body.get("model", self._model)),
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            search_result_count=len(
                {
                    annotation.get("url_citation", {}).get("url")
                    for annotation in annotations
                    if annotation.get("type") == "url_citation"
                    and annotation.get("url_citation", {}).get("url")
                }
            ),
            # "length" means the response was cut off by max_tokens, not
            # that the model finished — the authoritative truncation signal
            # (#261), found missing live when a real dossier response
            # silently truncated mid-generation with nothing to flag it.
            finish_reason=choice.get("finish_reason"),
            latency_ms=int((perf_counter() - start) * 1000),
        )
