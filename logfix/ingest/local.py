"""Local repository file discovery."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import pathspec
import yaml  # type: ignore


@dataclass(frozen=True)
class SourceFile:
    """Represents a file in the repository."""

    path: Path
    relative_path: str
    text: str
    sha256: str


def discover_files(root_path: Path, config_path: Path | None = None) -> list[SourceFile]:
    """Walk a local path and return SourceFile objects for relevant files.

    Args:
        root_path: Root directory to scan
        config_path: Optional path to .logfix.yml for exclude patterns

    Returns:
        List of SourceFile objects
    """
    if not root_path.exists():
        raise ValueError('exists')

    if not root_path.is_dir():
        raise ValueError('dir')

    # Default exclusions for non-source files (VCS, editor configs, OS files, etc.)
    # These are files we typically don't want to analyze for missing log statements
    default_excludes = {
        '.gitignore',
        '.gitattributes',
        '.gitmodules',
        '.hgignore',
        '.bzrignore',
        '.DS_Store',
        'Thumbs.db',
        '.editorconfig',
        '.prettierrc',
        '.eslintrc',
        '.jshintrc',
        '.flake8',
        '.pytest.ini',
        'pyproject.toml',
        'setup.py',
        'requirements.txt',
        'Pipfile',
        'poetry.lock',
        'Makefile',
        'CMakeLists.txt',
        '.logfix.yml',  # Our own config file
    }

    # Maximum file size in bytes (1 MB)
    _MAX_FILE_SIZE = 1_000_000

    # Load exclude patterns from various sources
    gitignore_spec: pathspec.PathSpec | None = _load_gitignore_spec(root_path)  # type: ignore[type-arg]
    logfix_spec: pathspec.PathSpec | None = _load_logfix_spec(root_path, config_path)  # type: ignore[type-arg]

    # Standard directory exclusions (skip walking these directories entirely)
    standard_exclude_dirs = {
        '.git',
        '.venv',
        'venv',
        'env',
        '.env',
        '__pycache__',
        'build',
        'dist',
        'node_modules',
        'site-packages',
        '.mypy_cache',
        '.ruff_cache',
        '.pytest_cache',
    }

    files: list[SourceFile] = []

    # Walk the directory tree, skipping excluded directories
    for file_path in root_path.rglob('*'):
        # Skip if it's not a file
        if not file_path.is_file():
            continue

        # Get relative path for matching
        try:
            relative_path = str(file_path.relative_to(root_path)).replace('\\', '/')
        except ValueError:
            # This shouldn't happen with rglob, but just in case
            continue

        # Check against default exclusions (non-source files)
        if file_path.name in default_excludes:
            continue

        # Check if file is in an excluded directory (should already be skipped by walk,
        # but double-check for edge cases)
        if any(part in standard_exclude_dirs for part in file_path.parts):
            continue

        # Check against .gitignore patterns
        if gitignore_spec and gitignore_spec.match_file(relative_path):
            continue

        # Check against .logfix.yml exclude patterns
        if logfix_spec and logfix_spec.match_file(relative_path):
            continue

        # Skip files over 1 MB
        if file_path.stat().st_size > _MAX_FILE_SIZE:
            continue

        # Try to read as UTF-8 text
        try:
            text = file_path.read_text(encoding='utf-8')
        except UnicodeDecodeError:
            # Skip non-UTF-8 files
            continue

        # Compute SHA256
        sha256_hash = hashlib.sha256(text.encode('utf-8')).hexdigest()

        files.append(
            SourceFile(
                path=file_path,
                relative_path=relative_path,
                text=text,
                sha256=sha256_hash,
            )
        )

    return files


def _load_gitignore_spec(root_path: Path) -> pathspec.PathSpec | None:  # type: ignore[type-arg]
    """Load .gitignore patterns from root directory and all parents.

    Args:
        root_path: Root directory to scan

    Returns:
        PathSpec for matching gitignore patterns, or None
    """
    gitignore_paths = []

    # Collect .gitignore files from root up to filesystem root
    current = root_path
    while current != current.parent:
        gitignore_path = current / '.gitignore'
        if gitignore_path.exists():
            gitignore_paths.append(gitignore_path)
        current = current.parent

    if not gitignore_paths:
        return None

    # Read all patterns
    patterns: list[str] = []
    for gitignore_path in gitignore_paths:
        try:
            content = gitignore_path.read_text(encoding='utf-8')
            # Split lines and filter out comments and empty lines
            lines = content.splitlines()
            for line in lines:
                stripped_line = line.strip()
                if stripped_line and not stripped_line.startswith('#'):
                    patterns.append(stripped_line)
        except Exception:
            # If we can't read a .gitignore, skip it
            continue

    if not patterns:
        return None

    return pathspec.PathSpec.from_lines('gitignore', patterns)


def _load_logfix_spec(root_path: Path, config_path: Path | None) -> pathspec.PathSpec | None:  # type: ignore[type-arg]
    """Load exclude patterns from .logfix.yml.

    Args:
        root_path: Root directory
        config_path: Optional explicit path to config file

    Returns:
        PathSpec for matching exclude patterns, or None if no config
    """
    # Determine config file path
    if config_path is not None:
        config_file = config_path
    else:
        config_file = root_path / '.logfix.yml'

    if not config_file.exists():
        return None

    try:
        config = yaml.safe_load(config_file.read_text(encoding='utf-8'))
        if not config or 'exclude' not in config:
            return None

        exclude_patterns = config['exclude']
        if not exclude_patterns:
            return None

        return pathspec.PathSpec.from_lines('gitignore', exclude_patterns)
    except Exception:
        # If we can't parse the config, continue without custom excludes
        return None
