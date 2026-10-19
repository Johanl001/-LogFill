"""Tests for convention detection and existing log identification."""

from logfix.analysis.conventions import (
    LoggingLibrary,
    MessageStyle,
    detect_conventions,
)
from logfix.analysis.existing_logs import is_log_call
from logfix.analysis.index import parse_module

ONE = 1
TWO = 2
MIN_CONFIDENCE = 0.8
ZERO_CONFIDENCE = 0.0


def test_detect_conventions_stdlib() -> None:
    """Test detecting standard library logging conventions."""
    code = (
        'import logging\n\n'
        'logger = logging.getLogger(__name__)\n\n'
        'def process(item):\n'
        '    logger.info("Processing item: %s", item)\n'
        '    try:\n'
        '        1 / 0\n'
        '    except ZeroDivisionError:\n'
        '        logger.exception("Failed processing: %s", item, exc_info=True)\n'
    )
    mod = parse_module(code, path='app.py', module_name='app')
    conventions = detect_conventions([mod])

    assert conventions.library == LoggingLibrary.LOGGING
    assert conventions.logger_variable == 'logger'
    assert conventions.uses_getlogger_name is True
    assert conventions.message_style == MessageStyle.PERCENT
    assert conventions.uses_exc_info is True
    assert conventions.level_histogram.get('info', 0) == ONE
    assert conventions.level_histogram.get('exception', 0) == ONE
    assert conventions.capitalization is True
    assert conventions.confidence >= MIN_CONFIDENCE


def test_detect_conventions_structlog() -> None:
    """Test detecting structlog conventions."""
    code = (
        'import structlog\n\n'
        'log = structlog.get_logger()\n\n'
        'def handle(request):\n'
        '    log.info("request_received", path=request.path, user_id=request.user)\n'
        '    log.error("request_failed", reason="timeout")\n'
    )
    mod = parse_module(code, path='server.py', module_name='server')
    conventions = detect_conventions([mod])

    assert conventions.library == LoggingLibrary.STRUCTLOG
    assert conventions.logger_variable == 'log'
    assert conventions.message_style == MessageStyle.STRUCTURED
    assert conventions.level_histogram.get('info', 0) == ONE
    assert conventions.level_histogram.get('error', 0) == ONE


def test_detect_conventions_loguru() -> None:
    """Test detecting loguru conventions."""
    code = (
        'from loguru import logger\n\n'
        'def compute(x):\n'
        '    logger.debug(f"Computing for {x}")\n'
        '    logger.warning(f"Value {x} is high")\n'
    )
    mod = parse_module(code, path='calc.py', module_name='calc')
    conventions = detect_conventions([mod])

    assert conventions.library == LoggingLibrary.LOGURU
    assert conventions.logger_variable == 'logger'
    assert conventions.message_style == MessageStyle.FSTRING
    assert conventions.level_histogram.get('debug', 0) == ONE
    assert conventions.level_histogram.get('warning', 0) == ONE


def test_detect_conventions_print_only() -> None:
    """Test detecting print-only logging."""
    code = 'def run():\n    print("Starting worker...")\n    print("Finished worker.")\n'
    mod = parse_module(code, path='worker.py', module_name='worker')
    conventions = detect_conventions([mod])

    assert conventions.library == LoggingLibrary.PRINT
    assert conventions.level_histogram.get('print', 0) == TWO


def test_detect_conventions_empty_repo() -> None:
    """Test convention detection with no logging at all."""
    code = 'def add(a, b):\n    return a + b\n'
    mod = parse_module(code, path='math_ops.py', module_name='math_ops')
    conventions = detect_conventions([mod])

    assert conventions.library == LoggingLibrary.NONE
    assert conventions.confidence == ZERO_CONFIDENCE
    # Safe defaults
    assert conventions.logger_variable == 'logger'
    assert conventions.message_style == MessageStyle.PERCENT


def test_detect_conventions_mixed() -> None:
    """Test convention detection when multiple styles are mixed."""
    code = (
        'import logging\n\n'
        'logger = logging.getLogger(__name__)\n\n'
        'def a():\n'
        '    logger.info("msg 1")\n'
        '    logger.info("msg 2")\n'
        '    print("debug msg")\n'
    )
    mod = parse_module(code, path='mixed.py', module_name='mixed')
    conventions = detect_conventions([mod])

    # logging should be majority over print
    assert conventions.library == LoggingLibrary.LOGGING


def test_is_log_call() -> None:
    """Test identifying log calls under various patterns."""
    code = (
        'import logging\n'
        'logger = logging.getLogger(__name__)\n\n'
        'logger.info("hello")\n'
        'logging.error("err")\n'
        'self.logger.warning("warn")\n'
        'print("debug")\n'
        'do_something("test")\n'
    )
    mod = parse_module(code, path='sample.py', module_name='sample')
    conventions = detect_conventions([mod])

    body = mod.tree.body if mod.tree else []
    first_stmt = body[2]
    second_stmt = body[3]
    third_stmt = body[4]
    fourth_stmt = body[5]
    fifth_stmt = body[6]

    assert is_log_call(first_stmt.value, conventions)
    assert is_log_call(second_stmt.value, conventions)
    assert is_log_call(third_stmt.value, conventions)
    assert not is_log_call(fourth_stmt.value, conventions)
    assert not is_log_call(fifth_stmt.value, conventions)
