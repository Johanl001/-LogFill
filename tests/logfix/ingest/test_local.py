"""Tests for logfix/ingest/local.py."""

import hashlib
from pathlib import Path

import pytest
from logfix.ingest.local import SourceFile, discover_files


def test_discover_files_basic(tmp_path: Path) -> None:
    """Test discovering files in a basic directory structure."""
    # Create test files
    (tmp_path / 'main.py').write_text("print('hello')")
    (tmp_path / 'utils.py').write_text('def helper(): pass')
    (tmp_path / 'README.md').write_text('# Test Project')
    # Create a file with invalid UTF-8 to test skipping
    (tmp_path / 'binary.bin').write_bytes(b'\xff\xfe\xfd')  # Invalid UTF-8

    # Create subdirectory
    subdir = tmp_path / 'src'
    subdir.mkdir()
    (subdir / 'app.py').write_text('import sys')

    # Create .git directory (should be excluded)
    git_dir = tmp_path / '.git'
    git_dir.mkdir()
    (git_dir / 'config').write_text('[core]')

    # Create __pycache__ directory (should be excluded)
    pycache_dir = tmp_path / '__pycache__'
    pycache_dir.mkdir()
    (pycache_dir / 'module.cpython-310.pyc').write_bytes(b'fake')

    files = discover_files(tmp_path)

    # Should find 4 files: main.py, utils.py, README.md, src/app.py
    # binary.bin is skipped due to invalid UTF-8
    EXPECTED_FILE_COUNT = 4
    assert len(files) == EXPECTED_FILE_COUNT

    relative_paths = {f.relative_path for f in files}
    expected = {'main.py', 'utils.py', 'README.md', 'src/app.py'}
    assert relative_paths == expected

    # Check that each file has correct content and SHA256
    for file_obj in files:
        expected_content = (tmp_path / file_obj.relative_path).read_text(encoding='utf-8')
        assert file_obj.text == expected_content

        expected_sha256 = hashlib.sha256(expected_content.encode('utf-8')).hexdigest()
        assert file_obj.sha256 == expected_sha256


def test_discover_files_respects_gitignore(tmp_path: Path) -> None:
    """Test that .gitignore patterns are respected."""
    # Create test files
    (tmp_path / 'keep.py').write_text('# keep this')
    (tmp_path / 'ignore.py').write_text('# ignore this')

    # Create .gitignore
    (tmp_path / '.gitignore').write_text('ignore.py\n')

    files = discover_files(tmp_path)

    # Should only find keep.py
    assert len(files) == 1
    assert files[0].relative_path == 'keep.py'


def test_discover_files_respects_logfix_yml(tmp_path: Path) -> None:
    """Test that .logfix.yml exclude patterns are respected."""
    # Create test files
    (tmp_path / 'keep.py').write_text('# keep this')
    (tmp_path / 'ignore.py').write_text('# ignore this')
    (tmp_path / 'also_ignore.txt').write_text('ignore this too')

    # Create .logfix.yml
    config_content = """
exclude:
  - ignore.py
  - "*.txt"
"""
    (tmp_path / '.logfix.yml').write_text(config_content.strip())

    files = discover_files(tmp_path)

    # Should only find keep.py
    assert len(files) == 1
    assert files[0].relative_path == 'keep.py'


def test_discover_files_size_limit(tmp_path: Path) -> None:
    """Test that files over 1 MB are skipped."""
    # Create a small file
    (tmp_path / 'small.py').write_text('# small')

    # Create a large file (>1MB)
    large_content = 'x' * (1_000_001)  # 1MB + 1 byte
    (tmp_path / 'large.py').write_text(large_content)

    files = discover_files(tmp_path)

    # Should only find small.py
    assert len(files) == 1
    assert files[0].relative_path == 'small.py'


def test_discover_files_handles_permission_errors(tmp_path: Path) -> None:
    """Test graceful handling of permission errors."""
    (tmp_path / 'accessible.py').write_text('# accessible')

    # Create a file and make it unreadable (if possible on this system)
    restricted = tmp_path / 'restricted.py'
    restricted.write_text('# restricted')
    try:
        restricted.chmod(0o000)  # No permissions
        files = discover_files(tmp_path)
        # Should still find accessible.py
        assert len(files) >= 1
        relative_paths = {f.relative_path for f in files}
        assert 'accessible.py' in relative_paths
    finally:
        # Restore permissions so cleanup can work
        restricted.chmod(0o644)


def test_sourcefile_dataclass() -> None:
    """Test SourceFile dataclass."""
    path = Path('/test/main.py')
    source_file = SourceFile(
        path=path,
        relative_path='main.py',
        text="print('hello')",
        sha256='abc123',
    )

    assert source_file.path == path
    assert source_file.relative_path == 'main.py'
    assert source_file.text == "print('hello')"
    assert source_file.sha256 == 'abc123'

    # Test immutability (frozen)
    with pytest.raises(Exception):
        source_file.text = 'modified'
