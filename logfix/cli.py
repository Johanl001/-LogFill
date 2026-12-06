"""LogFix CLI entry point."""

import json
import sys
from pathlib import Path

import typer
from pydantic import ValidationError

from logfix import __version__
from logfix.analysis.conventions import (
    LoggingLibrary,
    MessageStyle,
    RepoConventions,
    detect_conventions,
)
from logfix.analysis.index import ParsedModule, parse_module
from logfix.candidates.finder import find_candidates
from logfix.candidates.models import Candidate
from logfix.generation.context import GenerationContext, build_context
from logfix.generation.generate import generate_suggestions
from logfix.ingest.local import discover_files
from logfix.llm.client import build_client
from logfix.patching.apply import validate_and_apply
from logfix.validation.models import (
    Suggestion,
    ValidationContext,
)
from logfix.validation.pipeline import validate_suggestion

app = typer.Typer(
    name='logfix',
    help='Missing-log detection and repair for Python repositories',
    add_completion=False,
)


def _read_suggestion(path: str) -> Suggestion:
    """Read a Suggestion from a JSON file or from stdin ('-')."""
    text = sys.stdin.read() if path == '-' else Path(path).read_text(encoding='utf-8')
    try:
        return Suggestion.model_validate_json(text)
    except ValidationError as e:
        typer.echo(f'Error: invalid suggestion JSON: {e}', err=True)
        raise typer.Exit(code=2) from e


def _read_conventions(raw: str) -> RepoConventions | None:
    """Parse --conventions JSON into RepoConventions, or None when empty."""
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        typer.echo(f'Error: invalid --conventions JSON: {e}', err=True)
        raise typer.Exit(code=2) from e
    return RepoConventions(
        library=LoggingLibrary(data.get('library', 'logging')),
        logger_variable=str(data.get('logger_variable', 'logger')),
        uses_getlogger_name=bool(data.get('uses_getlogger_name', True)),
        message_style=MessageStyle(data.get('message_style', 'percent')),
        uses_exc_info=bool(data.get('uses_exc_info', False)),
        level_histogram={str(k): int(v) for k, v in data.get('level_histogram', {}).items()},
        capitalization=bool(data.get('capitalization', True)),
        trailing_period=bool(data.get('trailing_period', False)),
        confidence=float(data.get('confidence', 1.0)),
    )


@app.command()
def scan(
    path: str = typer.Argument(..., help='Path to repository'),
    format: str = typer.Option('text', '--format', '-f', help='Output format: text or json'),
    rules: str = typer.Option('', '--rules', '-r', help='Comma-separated list of rules to run'),
    config: str = typer.Option('', '--config', '-c', help='Path to .logfix.yml config'),
) -> None:
    """Scan a repository for missing log statements."""
    target_path = Path(path)
    if not target_path.exists():
        typer.echo(f'Error: Path does not exist: {path}', err=True)
        raise typer.Exit(code=2)

    format_lower = format.lower()
    if format_lower not in {'text', 'json'}:
        typer.echo(f'Error: Unsupported format "{format}". Choose "text" or "json".', err=True)
        raise typer.Exit(code=2)

    active_rules = {r.strip() for r in rules.split(',') if r.strip()} if rules else None
    config_path = Path(config) if config else None

    try:
        source_files = discover_files(target_path, config_path=config_path)
    except Exception as e:
        typer.echo(f'Error discovering files: {e}', err=True)
        raise typer.Exit(code=3) from e

    # Filter for Python files
    py_files = [f for f in source_files if f.relative_path.endswith('.py')]

    modules = []
    for f in py_files:
        mod = parse_module(source=f.text, path=f.relative_path)
        modules.append(mod)

    conventions = detect_conventions(modules)

    all_candidates: list[Candidate] = []
    all_warnings: list[str] = []

    for mod in modules:
        cands, warns = find_candidates(mod, conventions=conventions, rules=active_rules)
        all_candidates.extend(cands)
        all_warnings.extend(warns)

    # Sort deterministically
    all_candidates.sort(key=lambda c: (c.file, c.anchor_line, c.pattern.value))

    if format_lower == 'json':
        output_data = [c.model_dump() for c in all_candidates]
        typer.echo(json.dumps(output_data, indent=2))
    else:
        typer.echo(f'Found {len(all_candidates)} missing log candidate(s):')
        for c in all_candidates:
            summary = (
                f'  {c.file}:{c.anchor_line} [{c.pattern.value}] '
                f'{c.qualified_name} (score: {c.rule_score})'
            )
            typer.echo(summary)
        if all_warnings:
            typer.echo('\nWarnings:')
            for w in all_warnings:
                typer.echo(f'  {w}')

    raise typer.Exit(code=0)


@app.command()
def fix(
    path: str = typer.Argument(..., help='Path to repository'),
    llm: str = typer.Option('fake', '--llm', help='LLM backend: fake, ollama, or hosted'),
    _dry_run: bool = typer.Option(
        True,
        '--dry-run/--apply',
        help='Write patch to file instead of applying',
    ),
    _max_logs_per_file: int = typer.Option(
        5, '--max-logs-per-file', help='Max logs to add per file'
    ),
    _report: str = typer.Option('', '--report', help='Path to write markdown report'),
) -> None:
    """Scan, suggest, validate, and patch missing logs."""
    typer.echo(f'Fixing {path} with {llm} (not implemented yet)')
    raise typer.Exit(code=3)


@app.command(name='validate-suggestion')
def validate_suggestion_command(  # noqa: PLR0913, PLR0917
    source_file: Path = typer.Argument(..., help='Path to the Python source file'),
    suggestion: str = typer.Argument(
        ..., help='Path to suggestion JSON file, or "-" to read from stdin'
    ),
    anchor_line: int = typer.Argument(..., help='1-based line where the log would be inserted'),
    pattern: str = typer.Option(
        ..., '--pattern', '-p', help='Candidate pattern name (e.g. swallowed_exception)'
    ),
    conventions: str = typer.Option(
        '', '--conventions', '-C', help='Repository conventions as JSON'
    ),
    format: str = typer.Option('text', '--format', '-f', help='Output format: text or json'),
) -> None:
    """Run all deterministic validators on a single suggestion and report the result."""
    format_lower = format.lower()
    if format_lower not in {'text', 'json'}:
        typer.echo(f'Error: Unsupported format "{format}". Choose "text" or "json".', err=True)
        raise typer.Exit(code=2)

    try:
        source = source_file.read_text(encoding='utf-8')
    except OSError as e:
        typer.echo(f'Error reading source file: {e}', err=True)
        raise typer.Exit(code=3) from e

    suggestion_obj = _read_suggestion(suggestion)
    module = parse_module(source=source, path=str(source_file))
    ctx = ValidationContext(conventions=_read_conventions(conventions))

    result = validate_suggestion(
        suggestion_obj,
        module,
        anchor_line=anchor_line,
        pattern=pattern,
        ctx=ctx,
    )

    if format_lower == 'json':
        typer.echo(json.dumps(result.model_dump(), indent=2))
    else:
        status = 'ACCEPTED' if result.accepted else 'REJECTED'
        typer.echo(f'Suggestion {result.suggestion_id}: {status}')
        for check in result.checks:
            reason = f': {check.reason}' if check.reason else ''
            typer.echo(f'  [{"PASS" if check.passed else "FAIL"}] {check.check}{reason}')

    raise typer.Exit(code=0 if result.accepted else 1)


@app.command(name='apply')
def apply_command(  # noqa: PLR0913, PLR0917
    source_file: Path = typer.Argument(..., help='Path to the Python source file'),
    suggestion: str = typer.Argument(
        ..., help='Path to suggestion JSON file, or "-" to read from stdin'
    ),
    anchor_line: int = typer.Argument(..., help='1-based line where the log would be inserted'),
    position: str = typer.Option(
        'before', '--position', help='Insert the log before or after the anchor statement'
    ),
    pattern: str = typer.Option(
        ..., '--pattern', '-p', help='Candidate pattern name (e.g. swallowed_exception)'
    ),
    output: Path | None = typer.Option(
        None, '--output', '-o', help='Write patched source to this file (default: stdout)'
    ),
    in_place: bool = typer.Option(
        False, '--in-place', help='Overwrite the source file with the patched source'
    ),
    conventions: str = typer.Option(
        '', '--conventions', '-C', help='Repository conventions as JSON'
    ),
) -> None:
    """Apply a validated suggestion to a source file and emit the patched source."""
    if position not in {'before', 'after'}:
        typer.echo('Error: --position must be "before" or "after"', err=True)
        raise typer.Exit(code=2)
    if output is not None and in_place:
        typer.echo('Error: use either --output or --in-place, not both', err=True)
        raise typer.Exit(code=2)

    try:
        source = source_file.read_text(encoding='utf-8')
    except OSError as e:
        typer.echo(f'Error reading source file: {e}', err=True)
        raise typer.Exit(code=3) from e

    suggestion_obj = _read_suggestion(suggestion)
    conventions_obj = _read_conventions(conventions)
    result = validate_and_apply(
        source,
        suggestion_obj,
        anchor_line=anchor_line,
        pattern=pattern,
        position=position,
        conventions=conventions_obj,
    )

    if not result.accepted:
        typer.echo(f'REJECTED: {result.rejection_reasons}', err=True)
        raise typer.Exit(code=1)

    assert result.patched_source is not None
    assert result.record is not None
    patched = result.patched_source
    record = result.record

    if in_place:
        source_file.write_text(patched, encoding='utf-8')
        destination = str(source_file)
    elif output is not None:
        output.write_text(patched, encoding='utf-8')
        destination = str(output)
    else:
        sys.stdout.write(patched)
        destination = 'stdout'

    added = ', '.join(str(n) for n in record.lines_added) or 'none'
    typer.echo(
        f'Applied={record.applied}, lines_added=[{added}], destination={destination}', err=True
    )
    if record.diff:
        typer.echo('--- diff ---', err=True)
        typer.echo(record.diff.rstrip('\n'), err=True)


def _build_modules(path: Path) -> list[ParsedModule]:
    """Parse all Python source files under ``path`` into modules."""
    try:
        source_files = discover_files(path)
    except Exception as e:
        typer.echo(f'Error discovering files: {e}', err=True)
        raise typer.Exit(code=3) from e

    py_files = [f for f in source_files if f.relative_path.endswith('.py')]
    modules: list[ParsedModule] = []
    for f in py_files:
        mod = parse_module(source=f.text, path=f.relative_path)
        modules.append(mod)
    return modules


def _collect_candidates(
    modules: list[ParsedModule],
    conventions: RepoConventions,
    max_logs_per_file: int,
) -> list[tuple[Candidate, ParsedModule]]:
    """Find candidates across modules, dedupe, and cap per-file count."""
    seen: set[tuple[str, int]] = set()
    candidate_modules: list[tuple[Candidate, ParsedModule]] = []
    for mod in modules:
        if mod.tree is None:
            continue
        cands, _warns = find_candidates(mod, conventions=conventions)
        for c in cands:
            key = (c.file, c.anchor_line)
            if key in seen:
                continue
            seen.add(key)
            candidate_modules.append((c, mod))

    candidate_modules.sort(key=lambda x: (x[0].file, x[0].anchor_line, x[0].pattern.value))

    per_file_counts: dict[str, int] = {}
    limited: list[tuple[Candidate, ParsedModule]] = []
    for cand, mod in candidate_modules:
        if per_file_counts.get(cand.file, 0) >= max_logs_per_file:
            continue
        per_file_counts[cand.file] = per_file_counts.get(cand.file, 0) + 1
        limited.append((cand, mod))
    return limited


def _build_contexts(
    limited: list[tuple[Candidate, ParsedModule]],
    conventions: RepoConventions,
    token_budget: int | None,
) -> tuple[
    list[GenerationContext],
    list[tuple[Candidate, ParsedModule]],
    dict[str, str],
]:
    """Build generation contexts (redacts secrets; None => skip)."""
    contexts: list[GenerationContext] = []
    context_candidates: list[tuple[Candidate, ParsedModule]] = []
    skipped_reasons: dict[str, str] = {}
    for cand, mod in limited:
        ctx = build_context(cand, mod, conventions, token_budget=token_budget)
        if ctx is None:
            skipped_reasons[cand.id] = 'skipped: secret redaction or context build failed'
            continue
        contexts.append(ctx)
        context_candidates.append((cand, mod))
    return contexts, context_candidates, skipped_reasons


def _validate_one(
    cand: Candidate,
    mod: ParsedModule,
    suggestion: Suggestion,
    conventions: RepoConventions,
    per_file_accepted: dict[str, int],
) -> tuple[bool, str | None]:
    """Validate ``suggestion`` against ``mod``; return (accepted, reason).

    Uses the enforced ``validate_and_apply`` API so no patch is ever
    written without every validator passing.
    """
    source = '\n'.join(mod.source_lines) if mod.source_lines else None
    if source is None:
        return False, 'no source available'

    result = validate_and_apply(
        source,
        suggestion,
        anchor_line=cand.anchor_line,
        pattern=cand.pattern.value,
        position=cand.position,
        conventions=conventions,
        ctx=ValidationContext(
            original_source=source,
            conventions=conventions,
            file_suggestion_count=per_file_accepted.get(cand.file, 0),
        ),
    )

    if result.accepted:
        return True, None
    return False, (result.rejection_reasons or ['validation failed'])[0]


def _report(
    accepted: list[tuple[Candidate, Suggestion]],
    rejected: list[tuple[Candidate, str]],
    skipped_reasons: dict[str, str],
    context_candidates: list[tuple[Candidate, ParsedModule]],
) -> None:
    """Print accepted/rejected/skipped suggestions."""
    total = len(accepted) + len(rejected) + len(skipped_reasons)
    typer.echo(f'Generated {total} suggestion(s):')
    for cand, suggestion in accepted:
        typer.echo(
            f'  ACCEPTED {cand.file}:{cand.anchor_line} [{cand.pattern.value}] '
            f'{suggestion.level}: {suggestion.message_template}'
        )
    for cand, reason in rejected:
        typer.echo(f'  REJECTED {cand.file}:{cand.anchor_line} [{cand.pattern.value}]: {reason}')
    for cand, _mod in context_candidates:
        cid = cand.id
        if cid in skipped_reasons:
            typer.echo(
                f'  SKIPPED  {cand.file}:{cand.anchor_line} '
                f'[{cand.pattern.value}]: {skipped_reasons[cid]}'
            )


@app.command()
def suggest(
    path: str = typer.Argument(..., help='Path to repository'),
    llm: str = typer.Option('fake', '--llm', help='LLM backend: fake, ollama, or hosted'),
    max_logs_per_file: int = typer.Option(
        5, '--max-logs-per-file', help='Max logs to add per file'
    ),
    max_workers: int = typer.Option(4, '--max-workers', help='Max concurrent LLM calls'),
    token_budget: int | None = typer.Option(
        None, '--token-budget', help='Token budget per context'
    ),
) -> None:
    """Scan, generate suggestions, validate, and report missing logs."""
    target_path = Path(path)
    if not target_path.exists():
        typer.echo(f'Error: Path does not exist: {path}', err=True)
        raise typer.Exit(code=2)

    modules = _build_modules(target_path)
    conventions = detect_conventions(modules)
    limited = _collect_candidates(modules, conventions, max_logs_per_file)

    client = build_client(llm)

    contexts, context_candidates, skipped_reasons = _build_contexts(
        limited, conventions, token_budget
    )

    results = generate_suggestions(contexts, client, max_workers=max_workers)

    accepted: list[tuple[Candidate, Suggestion]] = []
    rejected: list[tuple[Candidate, str]] = []
    per_file_accepted: dict[str, int] = {}

    for (cand, mod), result in zip(context_candidates, results):
        if result.skipped:
            skipped_reasons[cand.id] = result.skip_reason or 'model signaled skip'
            continue
        if result.error:
            rejected.append((cand, result.error))
            continue
        if result.suggestion is None:
            rejected.append((cand, 'no suggestion produced'))
            continue

        accepted_flag, reason = _validate_one(
            cand, mod, result.suggestion, conventions, per_file_accepted
        )
        if accepted_flag:
            accepted.append((cand, result.suggestion))
            per_file_accepted[cand.file] = per_file_accepted.get(cand.file, 0) + 1
        else:
            rejected.append((cand, reason or 'validation failed'))

    _report(accepted, rejected, skipped_reasons, context_candidates)

    raise typer.Exit(code=0 if not rejected else 1)


@app.command()
def version() -> None:
    """Show version."""
    typer.echo(__version__)


if __name__ == '__main__':
    app()
