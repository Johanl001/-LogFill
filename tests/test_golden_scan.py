"""Golden tests for logfix scan CLI command."""

import json
from pathlib import Path

from logfix.cli import app
from typer.testing import CliRunner

runner = CliRunner()
USAGE_ERROR_CODE = 2


def test_scan_buggy_app_golden() -> None:
    """Golden test: scanning buggy_app matches expected.json exactly."""
    repo_dir = Path('tests/fixtures/repos/buggy_app')
    expected_file = repo_dir / 'expected.json'
    expected_data = json.loads(expected_file.read_text(encoding='utf-8'))

    result = runner.invoke(app, ['scan', str(repo_dir), '--format', 'json'])
    assert result.exit_code == 0

    actual_data = json.loads(result.stdout)
    assert actual_data == expected_data


def test_scan_clean_app_golden() -> None:
    """Golden test: scanning clean_app produces zero candidates."""
    repo_dir = Path('tests/fixtures/repos/clean_app')
    result = runner.invoke(app, ['scan', str(repo_dir), '--format', 'json'])
    assert result.exit_code == 0

    actual_data = json.loads(result.stdout)
    assert actual_data == []


def test_scan_text_format() -> None:
    """Test text output format of scan command."""
    repo_dir = Path('tests/fixtures/repos/buggy_app')
    result = runner.invoke(app, ['scan', str(repo_dir), '--format', 'text'])
    assert result.exit_code == 0
    assert 'missing log candidate(s)' in result.stdout
    assert 'swallowed_exception' in result.stdout


def test_scan_invalid_path() -> None:
    """Test scan error on non-existent path."""
    result = runner.invoke(app, ['scan', 'non_existent_path_xyz'])
    assert result.exit_code == USAGE_ERROR_CODE
    assert 'does not exist' in result.stderr or 'does not exist' in result.stdout
