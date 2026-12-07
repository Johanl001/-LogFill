"""LLM-driven log-suggestion generation and orchestration.

Calls the model through :class:`logfix.llm.client.LLMClient`, renders versioned
prompts from ``logfix/generation/prompts/``, parses and validates the JSON
output, performs exactly one repair attempt on failure, and caches results by
sha256(context + prompt_version + model) so repeated scans cost nothing.
"""

from __future__ import annotations

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import jinja2

from logfix.generation.context import GenerationContext
from logfix.llm.client import LLMClient, LLMResponse
from logfix.validation.models import Suggestion

PROMPT_VERSION = 'v1'
_PROMPTS_DIR = Path(__file__).resolve().parent / 'prompts' / PROMPT_VERSION
_CASSETTE_DIR = Path('tests/cassettes')

_VALID_SUGGESTION_KEYS = {
    'candidate_id',
    'level',
    'message_template',
    'variables',
    'rationale',
    'confidence',
}

_MAX_REPAIR_ATTEMPTS = 1
_MAX_TEMPLATE_LEN = 120
_MAX_RATIONALE_LEN = 200

_JINJA_ENV = jinja2.Environment(
    loader=jinja2.FileSystemLoader(str(_PROMPTS_DIR)),
    autoescape=False,
    keep_trailing_newline=True,
)


@dataclass(frozen=True)
class GenerateResult:
    """Outcome of generating a suggestion for one candidate."""

    candidate_id: str
    suggestion: Suggestion | None
    skipped: bool
    skip_reason: str | None
    error: str | None


def _strip_markdown_fences(text: str) -> str:
    """Remove ```` ```json ```` / ```` ``` ```` fences from model output."""
    text = text.strip()
    if text.startswith('```'):
        text = re.sub(r'^```[a-zA-Z]*\n', '', text)
        text = re.sub(r'\n```$', '', text)
    return text.strip()


def _cache_key(context: GenerationContext, model: str) -> str:
    """Compute a deterministic cache key for a context + model pair."""
    payload = {
        'context': context.to_prompt_dict(),
        'prompt_version': PROMPT_VERSION,
        'model': model,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode('utf-8')).hexdigest()


def _read_cassette(key: str) -> dict[str, Any] | None:
    """Load a cached generation result from disk, if present."""
    path = _CASSETTE_DIR / f'{key}.json'
    if not path.exists():
        return None
    try:
        return cast('dict[str, Any] | None', json.loads(path.read_text(encoding='utf-8')))
    except (json.JSONDecodeError, OSError):
        return None


def _write_cassette(key: str, data: dict[str, Any]) -> None:
    """Persist a generation result to the cassette cache."""
    _CASSETTE_DIR.mkdir(parents=True, exist_ok=True)
    path = _CASSETTE_DIR / f'{key}.json'
    path.write_text(json.dumps(data, indent=2), encoding='utf-8')


def _validate_field_types(data: dict[str, Any]) -> list[str]:
    """Return type-validation errors for suggestion fields."""
    errors: list[str] = []
    if not isinstance(data.get('level'), str):
        errors.append('level must be a string')
    if not isinstance(data.get('message_template'), str):
        errors.append('message_template must be a string')
    if not isinstance(data.get('variables'), list):
        errors.append('variables must be a list')
    if not isinstance(data.get('rationale'), str):
        errors.append('rationale must be a string')
    if 'confidence' in data and not isinstance(data.get('confidence'), (int, float)):
        errors.append('confidence must be a number')
    return errors


def _validate_lengths(data: dict[str, Any]) -> list[str]:
    """Return length-validation errors for suggestion fields."""
    errors: list[str] = []
    template = data.get('message_template', '')
    if isinstance(template, str) and len(template) > _MAX_TEMPLATE_LEN:
        errors.append(f'Message template exceeds {_MAX_TEMPLATE_LEN} chars (got {len(template)})')
    rationale = data.get('rationale', '')
    if isinstance(rationale, str) and len(rationale) > _MAX_RATIONALE_LEN:
        errors.append(f'Rationale exceeds {_MAX_RATIONALE_LEN} chars')
    return errors


def _validate_placeholders(data: dict[str, Any]) -> list[str]:
    """Return placeholder-count errors for a suggestion payload."""
    errors: list[str] = []
    template = data.get('message_template', '')
    variables = data.get('variables', [])
    if isinstance(template, str) and isinstance(variables, list):
        placeholders = re.findall(r'(?<!%)%([a-zA-Z%])', template)
        specs = [s for s in placeholders if s != '%']
        if len(specs) != len(variables):
            errors.append('Placeholder count does not match variable count')
    return errors


def _validate_suggestion_payload(data: dict[str, Any]) -> str | None:
    """Return an error string if ``data`` is not a valid suggestion payload.

    Returns None when the payload is valid.
    """
    if not isinstance(data, dict):
        return 'Payload is not a JSON object'

    errors: list[str] = []

    extra = set(data.keys()) - _VALID_SUGGESTION_KEYS - {'skip', 'reason'}
    if extra:
        errors.append(f'Unexpected fields: {sorted(extra)}')

    if data.get('skip'):
        if not isinstance(data.get('reason'), str):
            errors.append('skip is true but reason is missing or not a string')
        return '; '.join(errors) or None

    required = {'candidate_id', 'level', 'message_template', 'variables', 'rationale'}
    missing = required - set(data.keys())
    if missing:
        errors.append(f'Missing required fields: {sorted(missing)}')

    errors.extend(_validate_field_types(data))
    errors.extend(_validate_lengths(data))
    errors.extend(_validate_placeholders(data))

    return '; '.join(errors) or None


def _parse_model_output(text: str) -> Suggestion | bool | str:
    """Parse model output into a Suggestion, a skip signal, or an error string.

    Returns:
        - Suggestion instance when a valid log suggestion is produced.
        - True when the model signals skip.
        - str error message when parsing/validation fails.
    """
    cleaned = _strip_markdown_fences(text)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as e:
        return f'Invalid JSON: {e.msg}'

    error = _validate_suggestion_payload(data)
    if error:
        return error

    if data.get('skip'):
        return True

    try:
        suggestion = Suggestion(
            candidate_id=str(data['candidate_id']),
            level=str(data['level']),
            message_template=str(data['message_template']),
            variables=[str(v) for v in data.get('variables', [])],
            rationale=str(data.get('rationale', '')),
            confidence=float(data.get('confidence', 0.5)),
        )
    except (KeyError, TypeError, ValueError) as e:
        return f'Failed to build Suggestion: {e}'

    return suggestion


def _render_user_prompt(context: GenerationContext) -> str:
    """Render the user prompt template with the generation context."""
    template = _JINJA_ENV.get_template('user.md')
    return template.render(**context.to_prompt_dict())


def _load_system_prompt() -> str:
    """Load the system prompt template."""
    return (_PROMPTS_DIR / 'system.md').read_text(encoding='utf-8')


def generate_suggestion(
    context: GenerationContext,
    client: LLMClient,
) -> GenerateResult:
    """Generate one log suggestion for ``context`` using ``client``.

    Performs exactly one repair attempt if the first output fails validation.
    Returns a :class:`GenerateResult`.
    """
    cache_key = _cache_key(context, client.model)
    cached = _read_cassette(cache_key)
    if cached is not None:
        if cached.get('skipped'):
            return GenerateResult(
                candidate_id=context.candidate.id,
                suggestion=None,
                skipped=True,
                skip_reason=cached.get('skip_reason'),
                error=None,
            )
        if cached.get('error'):
            return GenerateResult(
                candidate_id=context.candidate.id,
                suggestion=None,
                skipped=False,
                skip_reason=None,
                error=cached.get('error'),
            )
        try:
            suggestion = Suggestion(**cached['suggestion'])
        except (TypeError, ValueError):
            suggestion = None
        return GenerateResult(
            candidate_id=context.candidate.id,
            suggestion=suggestion,
            skipped=False,
            skip_reason=None,
            error=None,
        )

    system_prompt = _load_system_prompt()
    user_prompt = _render_user_prompt(context)

    def _attempt(system: str, user: str, repair_info: str | None = None) -> GenerateResult:
        user_with_repair = user
        if repair_info:
            user_with_repair = (
                user + '\n\n--- REPAIR REQUEST ---\n'
                f'Your previous output was rejected: {repair_info}\n'
                'Please correct it and output valid JSON only.'
            )
        response: LLMResponse = client.complete(
            system, user_with_repair, max_tokens=512, temperature=0.0
        )
        parsed = _parse_model_output(response.text)

        if isinstance(parsed, Suggestion):
            if parsed.candidate_id != context.candidate.id:
                # Reject suggestions whose candidate ID does not match the request.
                mismatch_msg = (
                    f'candidate_id {parsed.candidate_id!r} does not match requested '
                    f'{context.candidate.id!r}'
                )
                if repair_info is None:
                    return _attempt(system, user, repair_info=mismatch_msg)
                _write_cassette(
                    cache_key,
                    {
                        'suggestion': None,
                        'skipped': False,
                        'skip_reason': None,
                        'error': mismatch_msg,
                    },
                )
                return GenerateResult(
                    candidate_id=context.candidate.id,
                    suggestion=None,
                    skipped=False,
                    skip_reason=None,
                    error=mismatch_msg,
                )
            data = {
                'candidate_id': parsed.candidate_id,
                'level': parsed.level,
                'message_template': parsed.message_template,
                'variables': parsed.variables,
                'rationale': parsed.rationale,
                'confidence': parsed.confidence,
            }
            _write_cassette(
                cache_key,
                {'suggestion': data, 'skipped': False, 'error': None},
            )
            return GenerateResult(
                candidate_id=context.candidate.id,
                suggestion=parsed,
                skipped=False,
                skip_reason=None,
                error=None,
            )

        if parsed is True:
            _write_cassette(
                cache_key,
                {
                    'suggestion': None,
                    'skipped': True,
                    'skip_reason': 'model signaled skip',
                    'error': None,
                },
            )
            return GenerateResult(
                candidate_id=context.candidate.id,
                suggestion=None,
                skipped=True,
                skip_reason='model signaled skip',
                error=None,
            )

        # parsed is a str error message
        if repair_info is None:
            # One repair attempt
            return _attempt(system, user, repair_info=str(parsed))

        _write_cassette(
            cache_key,
            {'suggestion': None, 'skipped': False, 'skip_reason': None, 'error': str(parsed)},
        )
        return GenerateResult(
            candidate_id=context.candidate.id,
            suggestion=None,
            skipped=False,
            skip_reason=None,
            error=str(parsed),
        )

    return _attempt(system_prompt, user_prompt)


def generate_suggestions(
    contexts: list[GenerationContext],
    client: LLMClient,
    max_workers: int = 4,
) -> list[GenerateResult]:
    """Generate suggestions for multiple contexts with bounded concurrency.

    Results are returned in the same order as ``contexts``.
    """
    results: dict[int, GenerateResult] = {}

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_index = {
            executor.submit(generate_suggestion, ctx, client): i for i, ctx in enumerate(contexts)
        }
        for future in as_completed(future_to_index):
            index = future_to_index[future]
            try:
                results[index] = future.result()
            except Exception as exc:  # noqa: BLE001 - convert any client failure to a per-candidate error
                results[index] = GenerateResult(
                    candidate_id=contexts[index].candidate.id,
                    suggestion=None,
                    skipped=False,
                    skip_reason=None,
                    error=f'Generation failed: {exc}',
                )

    return [results[i] for i in sorted(results)]
