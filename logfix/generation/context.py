"""Build generation context for LLM log-suggestion generation.

For each candidate, assembles the context the model needs: the enclosing
function source, callee signatures/docstrings resolved within the repo,
anchor-line surroundings, detected conventions, allowed levels, in-scope
variables, and similar existing log statements.

Secrets/PII are scanned and redacted before the context leaves the process.
If a redaction touches the function under analysis, the candidate is skipped.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from typing import Any

from logfix.analysis.conventions import RepoConventions
from logfix.analysis.existing_logs import is_log_call
from logfix.analysis.index import FunctionInfo, ParsedModule
from logfix.candidates.models import Candidate
from logfix.validation.level_policy import load_level_policy
from logfix.validation.scope import get_definitely_bound_names

# ---------------------------------------------------------------------------
# Secret / PII scanning
# ---------------------------------------------------------------------------

_SENSITIVE_NAME_PATTERNS = {
    'password',
    'passwd',
    'secret',
    'token',
    'api_key',
    'apikey',
    'authorization',
    'cookie',
    'session',
    'otp',
    'ssn',
    'cvv',
    'card',
    'private_key',
    'credential',
}

_EMAIL_REGEX = re.compile(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+')
_PHONE_REGEX = re.compile(r'(\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}')
_BEARER_REGEX = re.compile(r'(?i)bearer\s+[a-zA-Z0-9_\-\.=:_+/]+')
_HEX_REGEX = re.compile(r'(?i)\b[0-9a-f]{32,}\b')
_BASE64_REGEX = re.compile(r'\b[A-Za-z0-9+/]{32,}={0,2}\b')

_REDACTED = '[REDACTED]'
_MIN_WORD_LEN = 2


def scan_and_redact(text: str) -> tuple[str, bool]:
    """Return ``(redacted_text, had_redaction)`` for ``text``.

    Redacts emails, phones, bearer tokens, long hex/base64 strings, and any
    identifier matching a sensitive name pattern.
    """
    had_redaction = False

    def _sub(pattern: re.Pattern[str], source: str) -> str:
        nonlocal had_redaction
        new_source, count = pattern.subn(_REDACTED, source)
        if count > 0:
            had_redaction = True
        return new_source

    result = _sub(_EMAIL_REGEX, text)
    result = _sub(_PHONE_REGEX, result)
    result = _sub(_BEARER_REGEX, result)
    result = _sub(_HEX_REGEX, result)
    result = _sub(_BASE64_REGEX, result)

    # Redact sensitive identifiers (whole words matching sensitive patterns).
    def _replace_ident(match: re.Match[str]) -> str:
        nonlocal had_redaction
        word = match.group(0)
        for pat in _SENSITIVE_NAME_PATTERNS:
            if pat in word.lower():
                had_redaction = True
                return _REDACTED
        return word

    result = re.sub(r'\b[A-Za-z_][A-Za-z0-9_]*\b', _replace_ident, result)
    return result, had_redaction


def _redact_list(strings: list[str]) -> tuple[list[str], bool]:
    """Redact every string in ``strings``, returning ``(redacted, had_redaction)``."""
    redacted: list[str] = []
    had_redaction = False
    for text in strings:
        clean, hit = scan_and_redact(text)
        redacted.append(clean)
        had_redaction = had_redaction or hit
    return redacted, had_redaction


# ---------------------------------------------------------------------------
# Context model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GenerationContext:
    """Everything the model needs to generate one log suggestion."""

    candidate: Candidate
    function_source: str
    class_name: str | None
    callee_signatures: list[str]
    callee_docstrings: list[str]
    anchor_context: str
    conventions: RepoConventions
    allowed_levels: list[str]
    in_scope_variables: list[str]
    similar_logs: list[str]
    prompt_version: str = 'v1'

    def to_prompt_dict(self) -> dict[str, Any]:
        """Render the context as a plain dict for prompt templating."""
        return {
            'candidate_id': self.candidate.id,
            'file': self.candidate.file,
            'qualified_name': self.candidate.qualified_name,
            'pattern': self.candidate.pattern.value,
            'anchor_line': self.candidate.anchor_line,
            'position': self.candidate.position,
            'function_source': self.function_source,
            'class_name': self.class_name,
            'callee_signatures': self.callee_signatures,
            'callee_docstrings': self.callee_docstrings,
            'anchor_context': self.anchor_context,
            'library': self.conventions.library.value,
            'logger_variable': self.conventions.logger_variable,
            'message_style': self.conventions.message_style.value,
            'uses_exc_info': self.conventions.uses_exc_info,
            'capitalization': self.conventions.capitalization,
            'trailing_period': self.conventions.trailing_period,
            'allowed_levels': self.allowed_levels,
            'in_scope_variables': self.in_scope_variables,
            'similar_logs': self.similar_logs,
            'prompt_version': self.prompt_version,
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _enclosing_function(module: ParsedModule, anchor_line: int) -> FunctionInfo | None:
    """Return the innermost function whose span contains ``anchor_line``.

    An outer function's range also encloses any nested functions, so prefer
    the function with the smallest span containing the anchor.
    """
    best: FunctionInfo | None = None
    best_span: int | None = None
    for fn in module.functions:
        if fn.start_line <= anchor_line <= fn.end_line:
            span = fn.end_line - fn.start_line
            if best_span is None or span < best_span:
                best = fn
                best_span = span
    return best


def _source_lines(lines: list[str], start: int, end: int) -> str:
    """Return 1-based inclusive source lines as a single string."""
    start = max(1, start)
    end = min(len(lines), end)
    if start > end:
        return ''
    return '\n'.join(lines[start - 1 : end])


def _resolve_callees(module: ParsedModule, fn: FunctionInfo) -> tuple[list[str], list[str]]:
    """Resolve function calls inside ``fn`` to repo functions.

    Returns (signatures, docstrings) for callees found within the repo only.
    """
    if module.tree is None:
        return [], []

    # Map short name -> FunctionInfo for quick lookup.
    name_to_fn: dict[str, FunctionInfo] = {}
    for f in module.functions:
        short_name = f.qualified_name.split('.')[-1]
        name_to_fn.setdefault(short_name, f)

    signatures: list[str] = []
    docstrings: list[str] = []
    seen: set[str] = set()

    class _CallFinder(ast.NodeTransformer):
        def visit_Call(self, node: ast.Call) -> Any:  # noqa: PLR6301
            if isinstance(node.func, ast.Name):
                target = name_to_fn.get(node.func.id)
                if target is not None and target.qualified_name not in seen:
                    seen.add(target.qualified_name)
                    params = ', '.join(target.parameters)
                    signatures.append(f'{target.qualified_name}({params})')
                    docstring = ast.get_docstring(target.node)
                    if docstring:
                        docstrings.append(docstring)
            return node

    finder = _CallFinder()
    finder.visit(fn.node)
    return signatures, docstrings


def _find_similar_logs(
    module: ParsedModule, anchor_line: int, conventions: RepoConventions | None, limit: int = 3
) -> list[str]:
    """Find up to ``limit`` existing log messages similar to the anchor context."""
    if module.tree is None or module.source_lines is None:
        return []

    anchor_text = _source_lines(module.source_lines, max(1, anchor_line - 2), anchor_line + 2)
    anchor_words = {w.lower() for w in re.split(r'\W+', anchor_text) if len(w) > _MIN_WORD_LEN}

    scored: list[tuple[int, str]] = []

    class _LogFinder(ast.NodeTransformer):
        def visit_Call(self, node: ast.Call) -> Any:  # noqa: PLR6301
            if conventions is not None and is_log_call(node, conventions):
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        msg = arg.value.strip()
                        if msg:
                            msg_words = {
                                w.lower() for w in re.split(r'\W+', msg) if len(w) > _MIN_WORD_LEN
                            }
                            overlap = len(anchor_words & msg_words)
                            if overlap > 0:
                                scored.append((overlap, msg))
                        break
            return node

    finder = _LogFinder()
    finder.visit(module.tree)

    scored.sort(key=lambda x: (-x[0], x[1]))
    return [msg for _, msg in scored[:limit]]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def build_context(
    candidate: Candidate,
    module: ParsedModule,
    conventions: RepoConventions,
    token_budget: int | None = None,
) -> GenerationContext | None:
    """Build a :class:`GenerationContext` for ``candidate``.

    Returns ``None`` if the candidate cannot be contextuallyized (e.g. no
    enclosing function found, or secret redaction touches the function
    source).
    """
    if module.tree is None or module.source_lines is None:
        return None

    fn = _enclosing_function(module, candidate.anchor_line)
    if fn is None:
        return None

    function_source = _source_lines(module.source_lines, fn.start_line, fn.end_line)

    # Secret scan every field that will be sent to the model. If redaction
    # touches any of them, skip the candidate so no secrets reach the LLM.
    function_source, had_redaction = scan_and_redact(function_source)
    if had_redaction:
        return None

    # Anchor context (lines around the insertion point).
    anchor_context, _ = scan_and_redact(
        _source_lines(
            module.source_lines,
            max(1, candidate.anchor_line - 3),
            candidate.anchor_line + 2,
        )
    )

    callee_signatures, callee_docstrings = _resolve_callees(module, fn)
    callee_signatures, hit = _redact_list(callee_signatures)
    had_redaction = had_redaction or hit
    callee_docstrings, hit = _redact_list(callee_docstrings)
    had_redaction = had_redaction or hit

    # Trim callee docstrings first under a token budget.
    if token_budget is not None:
        estimated = (
            len(function_source.split())
            + sum(len(d.split()) for d in callee_docstrings)
            + len(anchor_context.split())
        )
        if estimated > token_budget:
            # Drop docstrings until we fit.
            while (
                callee_docstrings
                and len(function_source.split())
                + sum(len(d.split()) for d in callee_docstrings)
                + len(anchor_context.split())
                > token_budget
            ):
                callee_docstrings.pop()

    allowed_levels = load_level_policy().get(candidate.pattern.value, [])

    in_scope_variables, hit = _redact_list(
        sorted(get_definitely_bound_names(module, candidate.anchor_line))
    )
    had_redaction = had_redaction or hit

    similar_logs, hit = _redact_list(_find_similar_logs(module, candidate.anchor_line, conventions))
    had_redaction = had_redaction or hit

    if had_redaction:
        return None

    return GenerationContext(
        candidate=candidate,
        function_source=function_source,
        class_name=fn.class_name,
        callee_signatures=callee_signatures,
        callee_docstrings=callee_docstrings,
        anchor_context=anchor_context,
        conventions=conventions,
        allowed_levels=allowed_levels,
        in_scope_variables=in_scope_variables,
        similar_logs=similar_logs,
    )
