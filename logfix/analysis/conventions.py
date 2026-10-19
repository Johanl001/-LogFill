"""Convention detector for Python repositories."""

import ast
import sys
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum

if sys.version_info >= (3, 11):  # noqa: UP036
    from enum import StrEnum
else:

    class StrEnum(str, Enum):  # noqa: UP042
        """Fallback StrEnum for Python < 3.11."""


from logfix.analysis.existing_logs import STANDARD_LOG_LEVELS
from logfix.analysis.index import ParsedModule

MAJORITY_THRESHOLD = 0.5
CONFIDENCE_FALLBACK_THRESHOLD = 0.6
PRINT_DEFAULT_CONFIDENCE = 0.8
ZERO_CONFIDENCE = 0.0


class LoggingLibrary(StrEnum):
    """Supported logging libraries."""

    LOGGING = 'logging'
    STRUCTLOG = 'structlog'
    LOGURU = 'loguru'
    PRINT = 'print'
    NONE = 'none'


class MessageStyle(StrEnum):
    """Log message formatting style."""

    PERCENT = 'percent'
    FSTRING = 'fstring'
    FORMAT = 'format'
    STRUCTURED = 'structured'


@dataclass
class RepoConventions:
    """Detected logging conventions for a repository."""

    library: LoggingLibrary
    logger_variable: str = 'logger'
    uses_getlogger_name: bool = True
    message_style: MessageStyle = MessageStyle.PERCENT
    uses_exc_info: bool = False
    level_histogram: dict[str, int] = field(default_factory=dict)
    capitalization: bool = True
    trailing_period: bool = False
    confidence: float = 1.0


@dataclass
class _InspectionCollector:
    """Internal accumulator for convention stats across ASTs."""

    library_counts: Counter[LoggingLibrary] = field(default_factory=Counter)
    logger_vars: Counter[str] = field(default_factory=Counter)
    style_counts: Counter[MessageStyle] = field(default_factory=Counter)
    level_histogram: Counter[str] = field(default_factory=Counter)
    uses_getlogger_name_count: int = 0
    total_getlogger_calls: int = 0
    uses_exc_info: bool = False
    capitalization_votes: int = 0
    trailing_period_votes: int = 0
    message_samples: int = 0


def _inspect_import_node(node: ast.AST, col: _InspectionCollector) -> None:
    """Inspect import statement nodes."""
    if isinstance(node, ast.Import):
        for alias in node.names:
            if alias.name == 'logging':
                col.library_counts[LoggingLibrary.LOGGING] += 1
            elif alias.name == 'structlog':
                col.library_counts[LoggingLibrary.STRUCTLOG] += 1
    elif isinstance(node, ast.ImportFrom):
        if node.module == 'logging':
            col.library_counts[LoggingLibrary.LOGGING] += 1
        elif node.module == 'structlog':
            col.library_counts[LoggingLibrary.STRUCTLOG] += 1
        elif node.module == 'loguru':
            col.library_counts[LoggingLibrary.LOGURU] += 2
            for alias in node.names:
                if alias.name == 'logger':
                    col.logger_vars['logger'] += 1


def _inspect_assign_node(node: ast.AST, col: _InspectionCollector) -> None:
    """Inspect variable assignments to find logger instantiations."""
    if not isinstance(node, ast.Assign) or len(node.targets) != 1:
        return
    target = node.targets[0]
    if not isinstance(target, ast.Name) or not isinstance(node.value, ast.Call):
        return

    target_name = target.id
    val = node.value
    func = val.func
    func_name = ''
    if isinstance(func, ast.Name):
        func_name = func.id
    elif isinstance(func, ast.Attribute):
        func_name = func.attr

    if func_name == 'getLogger':
        col.logger_vars[target_name] += 1
        col.library_counts[LoggingLibrary.LOGGING] += 1
        col.total_getlogger_calls += 1
        if val.args and isinstance(val.args[0], ast.Name) and val.args[0].id == '__name__':
            col.uses_getlogger_name_count += 1
    elif func_name == 'get_logger':
        col.logger_vars[target_name] += 1
        col.library_counts[LoggingLibrary.STRUCTLOG] += 1


def _sample_text(text: str, col: _InspectionCollector) -> None:
    """Sample capitalization and punctuation of a log string."""
    if text:
        col.message_samples += 1
        if text[0].isupper():
            col.capitalization_votes += 1
        if text.endswith('.'):
            col.trailing_period_votes += 1


def _inspect_style(node: ast.Call, col: _InspectionCollector) -> None:
    """Inspect argument formatting style of a call."""
    has_extra_kwargs = any(
        kw.arg not in {'exc_info', 'stack_info', 'stacklevel', 'extra'}
        for kw in node.keywords
        if kw.arg is not None
    )
    if has_extra_kwargs:
        col.style_counts[MessageStyle.STRUCTURED] += 1
        return

    if not node.args:
        return

    first_arg = node.args[0]
    if isinstance(first_arg, ast.JoinedStr):
        col.style_counts[MessageStyle.FSTRING] += 1
    elif (
        isinstance(first_arg, ast.Call)
        and isinstance(first_arg.func, ast.Attribute)
        and first_arg.func.attr == 'format'
    ):
        col.style_counts[MessageStyle.FORMAT] += 1
    else:
        col.style_counts[MessageStyle.PERCENT] += 1

    if isinstance(first_arg, ast.Constant):
        _sample_text(str(first_arg.value), col)


def _inspect_call_node(node: ast.AST, col: _InspectionCollector) -> None:
    """Inspect call sites for logging levels and patterns."""
    if not isinstance(node, ast.Call):
        return

    func = node.func
    if isinstance(func, ast.Name) and func.id == 'print':
        col.library_counts[LoggingLibrary.PRINT] += 1
        col.level_histogram['print'] += 1
        if node.args and isinstance(node.args[0], ast.Constant):
            _sample_text(str(node.args[0].value), col)
        return

    if isinstance(func, ast.Attribute) and func.attr in STANDARD_LOG_LEVELS:
        col.level_histogram[func.attr] += 1
        if isinstance(func.value, ast.Name):
            col.logger_vars[func.value.id] += 1

        for kw in node.keywords:
            if kw.arg == 'exc_info':
                col.uses_exc_info = True

        _inspect_style(node, col)


def _resolve_library_and_confidence(
    col: _InspectionCollector,
) -> tuple[LoggingLibrary, float]:
    """Determine majority library and confidence score."""
    non_print = Counter({k: v for k, v in col.library_counts.items() if k != LoggingLibrary.PRINT})
    if non_print:
        chosen = non_print.most_common(1)[0][0]
        total = sum(non_print.values())
        conf = (non_print[chosen] / total) if total > 0 else 1.0
        return chosen, conf

    if col.library_counts[LoggingLibrary.PRINT] > 0:
        return LoggingLibrary.PRINT, PRINT_DEFAULT_CONFIDENCE

    return LoggingLibrary.NONE, ZERO_CONFIDENCE


def detect_conventions(modules: list[ParsedModule]) -> RepoConventions:
    """Analyze a collection of parsed modules to detect logging conventions."""
    col = _InspectionCollector()

    for mod in modules:
        if mod.tree is None:
            continue
        for node in ast.walk(mod.tree):
            _inspect_import_node(node, col)
            _inspect_assign_node(node, col)
            _inspect_call_node(node, col)

    chosen_library, confidence = _resolve_library_and_confidence(col)

    chosen_var = col.logger_vars.most_common(1)[0][0] if col.logger_vars else 'logger'

    if chosen_library == LoggingLibrary.STRUCTLOG:
        chosen_style = MessageStyle.STRUCTURED
    elif col.style_counts:
        chosen_style = col.style_counts.most_common(1)[0][0]
    else:
        chosen_style = MessageStyle.PERCENT

    uses_getlogger_name = (
        (col.uses_getlogger_name_count / col.total_getlogger_calls >= MAJORITY_THRESHOLD)
        if col.total_getlogger_calls > 0
        else True
    )

    capitalization = (
        (col.capitalization_votes / col.message_samples >= MAJORITY_THRESHOLD)
        if col.message_samples > 0
        else True
    )
    trailing_period = (
        (col.trailing_period_votes / col.message_samples >= MAJORITY_THRESHOLD)
        if col.message_samples > 0
        else False
    )

    if 0 < confidence < CONFIDENCE_FALLBACK_THRESHOLD:
        chosen_library = LoggingLibrary.LOGGING
        chosen_style = MessageStyle.PERCENT

    return RepoConventions(
        library=chosen_library,
        logger_variable=chosen_var,
        uses_getlogger_name=uses_getlogger_name,
        message_style=chosen_style,
        uses_exc_info=col.uses_exc_info,
        level_histogram=dict(col.level_histogram),
        capitalization=capitalization,
        trailing_period=trailing_period,
        confidence=round(confidence, 2),
    )
