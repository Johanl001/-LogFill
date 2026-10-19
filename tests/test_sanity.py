"""Trivial sanity test to ensure the test suite runs."""

import logfix

EXPECTED_VERSION = '0.1.0'
TWO = 2


def test_sanity() -> None:
    """Basic test that always passes."""
    assert 1 + 1 == TWO


def test_import_logfix() -> None:
    """Ensure logfix can be imported."""
    assert logfix.__version__ == EXPECTED_VERSION
