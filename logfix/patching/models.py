"""Data models for the patching layer."""

from dataclasses import dataclass, field


@dataclass
class PatchRecord:
    """Records the result of applying a suggestion to a source file."""

    suggestion_id: str
    file_path: str
    lines_added: list[int] = field(default_factory=list)
    diff: str = ''
    applied: bool = False
    rejection_reason: str | None = None
