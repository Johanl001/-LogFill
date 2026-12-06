"""LLM client interface and implementations for log-suggestion generation.

All LLM calls in LogFix go through this module. It is the only module that
talks to a model; stdlib ``urllib`` is used so no LLM SDK is required.
"""

from __future__ import annotations

import enum
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):  # noqa: UP036
    from enum import StrEnum
else:

    class StrEnum(str, enum.Enum):  # noqa: UP042
        """Fallback StrEnum for Python < 3.11."""


DEFAULT_OLLAMA_BASE_URL = 'http://localhost:11434'
DEFAULT_OLLAMA_MODEL = 'llama3.2'
DEFAULT_HOSTED_MODEL = 'claude-3-haiku-20240307'
DEFAULT_MAX_RETRIES = 3
DEFAULT_RETRY_BASE_DELAY = 0.5

# Rough cost estimates (USD per 1,000 tokens). Local/fake backends are free.
_TOKEN_COST_PER_1K_USD: dict[str, float] = {
    'fake': 0.0,
    'ollama': 0.0,
}


class LLMBackend(StrEnum):
    """Supported LLM backends."""

    FAKE = 'fake'
    OLLAMA = 'ollama'
    HOSTED = 'hosted'


@dataclass(frozen=True)
class LLMResponse:
    """Result of a single ``complete`` call."""

    text: str
    input_tokens: int
    output_tokens: int
    model: str
    latency_ms: float


class BudgetExceeded(RuntimeError):
    """Raised when the per-scan token or dollar budget is exhausted."""

    def __init__(
        self,
        tokens_used: int | None = None,
        token_budget: int | None = None,
        cost_usd_used: float | None = None,
        cost_budget_usd: float | None = None,
    ) -> None:
        if tokens_used is not None:
            message = f'Token budget exceeded: {tokens_used} used, {token_budget} allowed.'
        else:
            message = (
                f'Cost budget exceeded: ${cost_usd_used:.4f} used, ${cost_budget_usd:.4f} allowed.'
            )
        super().__init__(message)
        self.tokens_used = tokens_used
        self.token_budget = token_budget
        self.cost_usd_used = cost_usd_used
        self.cost_budget_usd = cost_budget_usd


class LLMConfigurationError(RuntimeError):
    """Raised when a backend is misconfigured (e.g. missing API key)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


class LLMClient(ABC):
    """Abstract LLM client.

    ``complete`` sends a system and user prompt and returns the model's text
    together with token accounting. Subclasses implement one backend each.
    """

    def __init__(
        self,
        backend: LLMBackend,
        model: str,
        token_budget: int | None = None,
        cost_budget_usd: float | None = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        self._backend = backend
        self._model = model
        self._token_budget = token_budget
        self._cost_budget_usd = cost_budget_usd
        self._max_retries = max_retries
        self._tokens_used = 0
        self._cost_usd_used = 0.0

    @property
    def backend(self) -> LLMBackend:
        return self._backend

    @property
    def model(self) -> str:
        return self._model

    @property
    def tokens_used(self) -> int:
        return self._tokens_used

    @property
    def cost_usd_used(self) -> float:
        return self._cost_usd_used

    @abstractmethod
    def complete(
        self, system: str, user: str, *, max_tokens: int, temperature: float = 0.0
    ) -> LLMResponse:
        """Send a chat completion and return the response."""

    @staticmethod
    def _count_tokens(text: str) -> int:
        """Approximate token count (whitespace-separated words)."""
        return max(1, len(text.split()))

    def _estimate_cost_usd(self, input_tokens: int, output_tokens: int) -> float:
        rate = _TOKEN_COST_PER_1K_USD.get(self._backend.value, 0.0)
        return (input_tokens + output_tokens) / 1000.0 * rate

    def _record(self, response: LLMResponse) -> None:
        self._tokens_used += response.input_tokens + response.output_tokens
        self._cost_usd_used += self._estimate_cost_usd(
            response.input_tokens, response.output_tokens
        )
        if self._token_budget is not None and self._tokens_used > self._token_budget:
            raise BudgetExceeded(tokens_used=self._tokens_used, token_budget=self._token_budget)
        if self._cost_budget_usd is not None and self._cost_usd_used > self._cost_budget_usd:
            raise BudgetExceeded(
                cost_usd_used=self._cost_usd_used,
                cost_budget_usd=self._cost_budget_usd,
            )


class FakeClient(LLMClient):
    """Scripted client for tests and offline runs.

    ``responses`` is returned in rotation, one per ``complete`` call. Every
    received prompt is recorded in ``received`` so tests can assert what was
    sent to the model.
    """

    def __init__(  # noqa: PLR0913, PLR0917
        self,
        responses: str | list[str] | None = None,
        model: str = 'fake',
        latency_ms: float = 0.0,
        token_budget: int | None = None,
        cost_budget_usd: float | None = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        super().__init__(
            LLMBackend.FAKE,
            model,
            token_budget=token_budget,
            cost_budget_usd=cost_budget_usd,
            max_retries=max_retries,
        )
        if responses is None:
            responses = [
                json.dumps(
                    {
                        'level': 'info',
                        'message_template': 'Started: %s',
                        'variables': ['item'],
                    }
                )
            ]
        if isinstance(responses, str):
            responses = [responses]
        self._responses = list(responses)
        self._response_cycle: Iterator[str] = iter([])
        self.latency_ms = latency_ms
        self.received: list[tuple[str, str]] = []

    def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int,  # noqa: ARG002 - unused by the fake backend
        temperature: float = 0.0,  # noqa: ARG002 - unused by the fake backend
    ) -> LLMResponse:
        self.received.append((system, user))
        try:
            text = next(self._response_cycle)
        except StopIteration:
            self._response_cycle = iter(self._responses)
            text = next(self._response_cycle)
        if self.latency_ms:
            time.sleep(self.latency_ms / 1000.0)
        response = LLMResponse(
            text=text,
            input_tokens=self._count_tokens(system) + self._count_tokens(user),
            output_tokens=self._count_tokens(text),
            model=self._model,
            latency_ms=self.latency_ms,
        )
        self._record(response)
        return response


class OllamaClient(LLMClient):
    """Local model client talking to Ollama's HTTP API."""

    def __init__(
        self,
        base_url: str = DEFAULT_OLLAMA_BASE_URL,
        model: str = DEFAULT_OLLAMA_MODEL,
        token_budget: int | None = None,
        cost_budget_usd: float | None = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        super().__init__(
            LLMBackend.OLLAMA,
            model,
            token_budget=token_budget,
            cost_budget_usd=cost_budget_usd,
            max_retries=max_retries,
        )
        self.base_url = base_url.rstrip('/')

    def complete(
        self, system: str, user: str, *, max_tokens: int, temperature: float = 0.0
    ) -> LLMResponse:
        payload = {
            'model': self._model,
            'prompt': f'{system}\n\n{user}',
            'stream': False,
            'options': {'temperature': temperature, 'num_predict': max_tokens},
        }
        data = json.dumps(payload).encode('utf-8')
        request = urllib.request.Request(
            f'{self.base_url}/api/generate',
            data=data,
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        last_error: str | None = None
        for attempt in range(1, self._max_retries + 1):
            try:
                start = time.monotonic()
                with urllib.request.urlopen(request, timeout=30) as resp:  # noqa: S310
                    body = resp.read().decode('utf-8')
                latency_ms = (time.monotonic() - start) * 1000.0
                break
            except (urllib.error.HTTPError, urllib.error.URLError, OSError) as exc:
                last_error = str(exc)
                if isinstance(exc, urllib.error.HTTPError) and exc.code not in {
                    408,
                    429,
                    500,
                    502,
                    503,
                    504,
                }:
                    raise
                if attempt == self._max_retries:
                    message = (
                        f'Ollama request failed after {self._max_retries} attempts: {last_error}'
                    )
                    raise LLMConfigurationError(message) from exc
                time.sleep(DEFAULT_RETRY_BASE_DELAY * (2 ** (attempt - 1)))
        else:  # pragma: no cover - unreachable when retries exhausted raises above
            message = f'Ollama request failed: {last_error}'
            raise LLMConfigurationError(message)

        try:
            parsed = json.loads(body)
        except json.JSONDecodeError as exc:
            message = f'Invalid JSON from Ollama: {body[:200]}'
            raise LLMConfigurationError(message) from exc
        text = str(parsed.get('response', ''))
        response = LLMResponse(
            text=text,
            input_tokens=int(parsed.get('prompt_eval_count', self._count_tokens(system + user))),
            output_tokens=int(parsed.get('eval_count', self._count_tokens(text))),
            model=str(parsed.get('model', self._model)),
            latency_ms=latency_ms,
        )
        self._record(response)
        return response


class HostedClient(LLMClient):
    """Hosted model client.

    Reads the API key from the environment (never logs it) and posts to a
    chat-completions endpoint configured via ``LOGFIX_HOSTED_BASE_URL``.
    """

    def __init__(  # noqa: PLR0913, PLR0917
        self,
        model: str = DEFAULT_HOSTED_MODEL,
        api_key_env: str = 'LOGFIX_HOSTED_API_KEY',
        base_url: str | None = None,
        token_budget: int | None = None,
        cost_budget_usd: float | None = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        super().__init__(
            LLMBackend.HOSTED,
            model,
            token_budget=token_budget,
            cost_budget_usd=cost_budget_usd,
            max_retries=max_retries,
        )
        self.api_key_env = api_key_env
        self.base_url = (base_url or os.environ.get('LOGFIX_HOSTED_BASE_URL') or '').rstrip('/')
        self._api_key = os.environ.get(api_key_env, '')

    def complete(
        self, system: str, user: str, *, max_tokens: int, temperature: float = 0.0
    ) -> LLMResponse:
        if not self._api_key:
            message = f'Missing API key in environment variable {self.api_key_env!r}'
            raise LLMConfigurationError(message)
        if not self.base_url:
            message = 'Missing LOGFIX_HOSTED_BASE_URL environment variable'
            raise LLMConfigurationError(message)
        payload = {
            'model': self._model,
            'messages': [
                {'role': 'system', 'content': system},
                {'role': 'user', 'content': user},
            ],
            'max_tokens': max_tokens,
            'temperature': temperature,
            'stream': False,
        }
        data = json.dumps(payload).encode('utf-8')
        request = urllib.request.Request(
            f'{self.base_url}/chat/completions',
            data=data,
            headers={
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {self._api_key}',
            },
            method='POST',
        )
        last_error: str | None = None
        for attempt in range(1, self._max_retries + 1):
            try:
                start = time.monotonic()
                with urllib.request.urlopen(request, timeout=30) as resp:  # noqa: S310
                    body = resp.read().decode('utf-8')
                latency_ms = (time.monotonic() - start) * 1000.0
                break
            except (urllib.error.HTTPError, urllib.error.URLError, OSError) as exc:
                last_error = str(exc)
                if isinstance(exc, urllib.error.HTTPError) and exc.code not in {
                    408,
                    429,
                    500,
                    502,
                    503,
                    504,
                }:
                    raise
                if attempt == self._max_retries:
                    message = (
                        f'Hosted request failed after {self._max_retries} attempts: {last_error}'
                    )
                    raise LLMConfigurationError(message) from exc
                time.sleep(DEFAULT_RETRY_BASE_DELAY * (2 ** (attempt - 1)))
        else:  # pragma: no cover - unreachable when retries exhausted raises above
            message = f'Hosted request failed: {last_error}'
            raise LLMConfigurationError(message)

        try:
            parsed = json.loads(body)
        except json.JSONDecodeError as exc:
            message = f'Invalid JSON from hosted endpoint: {body[:200]}'
            raise LLMConfigurationError(message) from exc
        choices = parsed.get('choices') or []
        text = ''
        if isinstance(choices, list):
            for item in choices:
                if not isinstance(item, dict):
                    continue
                first_message: dict[str, Any] = item.get('message') or {}
                if isinstance(first_message, dict):
                    text = str(first_message.get('content', ''))
                    break
        usage = parsed.get('usage') or {}
        response = LLMResponse(
            text=text,
            input_tokens=int(usage.get('prompt_tokens', self._count_tokens(system + user))),
            output_tokens=int(usage.get('completion_tokens', self._count_tokens(text))),
            model=str(parsed.get('model', self._model)),
            latency_ms=latency_ms,
        )
        self._record(response)
        return response


class RecordingClient(LLMClient):
    """Wraps another client and saves each request/response to cassettes.

    Cassettes live in ``cassette_dir`` (default ``tests/cassettes``) keyed by a
    hash of the request, so repeated scans replay from disk instead of calling
    the model again.
    """

    def __init__(
        self,
        client: LLMClient,
        cassette_dir: str | Path = Path('tests/cassettes'),
    ) -> None:
        super().__init__(
            client.backend,
            client.model,
            token_budget=client._token_budget,
            cost_budget_usd=client._cost_budget_usd,
            max_retries=client._max_retries,
        )
        self._client = client
        self._cassette_dir = Path(cassette_dir)

    def complete(
        self, system: str, user: str, *, max_tokens: int, temperature: float = 0.0
    ) -> LLMResponse:
        key = hashlib.sha256(
            json.dumps(
                {
                    'model': self._client.model,
                    'system': system,
                    'user': user,
                    'max_tokens': max_tokens,
                    'temperature': temperature,
                },
                sort_keys=True,
            ).encode('utf-8')
        ).hexdigest()[:16]
        cassette_path = self._cassette_dir / f'{key}.json'
        if cassette_path.exists():
            data = json.loads(cassette_path.read_text(encoding='utf-8'))
            response = LLMResponse(**data)
            self._record(response)
            return response

        response = self._client.complete(
            system, user, max_tokens=max_tokens, temperature=temperature
        )
        self._cassette_dir.mkdir(parents=True, exist_ok=True)
        cassette_path.write_text(
            json.dumps(
                {
                    'text': response.text,
                    'input_tokens': response.input_tokens,
                    'output_tokens': response.output_tokens,
                    'model': response.model,
                    'latency_ms': response.latency_ms,
                },
                indent=2,
            ),
            encoding='utf-8',
        )
        self._record(response)
        return response

    @property
    def tokens_used(self) -> int:
        return self._client.tokens_used

    @property
    def cost_usd_used(self) -> float:
        return self._client.cost_usd_used

    @property
    def received(self) -> list[tuple[str, str]]:
        return getattr(self._client, 'received', [])


def build_client(
    backend: str | LLMBackend = LLMBackend.FAKE,
    model: str | None = None,
    token_budget: int | None = None,
    cost_budget_usd: float | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> LLMClient:
    """Factory for LLM clients by backend name.

    Client-specific constructor arguments (e.g. ``responses`` for
    ``FakeClient``, ``base_url`` for ``OllamaClient``) should be passed by
    constructing the client directly.
    """
    backend_enum = LLMBackend(backend)
    if backend_enum is LLMBackend.FAKE:
        return FakeClient(
            model=model or 'fake',
            token_budget=token_budget,
            cost_budget_usd=cost_budget_usd,
            max_retries=max_retries,
        )
    if backend_enum is LLMBackend.OLLAMA:
        return OllamaClient(
            model=model or DEFAULT_OLLAMA_MODEL,
            token_budget=token_budget,
            cost_budget_usd=cost_budget_usd,
            max_retries=max_retries,
        )
    return HostedClient(
        model=model or DEFAULT_HOSTED_MODEL,
        token_budget=token_budget,
        cost_budget_usd=cost_budget_usd,
        max_retries=max_retries,
    )
