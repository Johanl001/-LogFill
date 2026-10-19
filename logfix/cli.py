"""LogFix CLI entry point."""

import typer

from logfix import __version__

app = typer.Typer(
    name='logfix',
    help='Missing-log detection and repair for Python repositories',
    add_completion=False,
)


@app.command()
def scan(
    path: str = typer.Argument(..., help='Path to repository'),
    _format: str = typer.Option('text', '--format', '-f', help='Output format: text or json'),
    _rules: str = typer.Option('', '--rules', '-r', help='Comma-separated list of rules to run'),
    _config: str = typer.Option('', '--config', '-c', help='Path to .logfix.yml config'),
) -> None:
    """Scan a repository for missing log statements."""
    typer.echo(f'Scanning {path} (not implemented yet)')
    raise typer.Exit(code=3)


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
