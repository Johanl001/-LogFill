"""LogFix CLI entry point."""

import json
from pathlib import Path

import typer

from logfix import __version__
from logfix.analysis.conventions import detect_conventions
from logfix.analysis.index import parse_module
from logfix.candidates.finder import find_candidates
from logfix.candidates.models import Candidate
from logfix.ingest.local import discover_files

app = typer.Typer(
    name='logfix',
    help='Missing-log detection and repair for Python repositories',
    add_completion=False,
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


@app.command()
def version() -> None:
    """Show version."""
    typer.echo(__version__)


if __name__ == '__main__':
    app()
