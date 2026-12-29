"""User-facing messages, filtered by verbosity and written to stderr.

Command results belong on stdout: print those with typer.echo().
"""

from enum import StrEnum

import typer


class Verbosity(StrEnum):
    QUIET = "quiet"
    BRIEF = "brief"
    VERBOSE = "verbose"
    DEBUG = "debug"
    TRACE = "trace"


_ORDER = list(Verbosity)
_current = Verbosity.BRIEF


def set_verbosity(level: Verbosity) -> None:
    global _current
    _current = level


def is_quiet() -> bool:
    return _current is Verbosity.QUIET


def _message(level: Verbosity, text: str) -> None:
    if _ORDER.index(level) <= _ORDER.index(_current):
        typer.echo(text, err=True)


def error(text: str) -> None:
    """Always shown, even with --quiet."""
    _message(Verbosity.QUIET, f"error: {text}")


def warning(text: str) -> None:
    _message(Verbosity.BRIEF, f"warning: {text}")


def info(text: str) -> None:
    """Progress and success messages, shown by default."""
    _message(Verbosity.BRIEF, text)


def verbose(text: str) -> None:
    _message(Verbosity.VERBOSE, text)


def debug(text: str) -> None:
    _message(Verbosity.DEBUG, f"debug: {text}")


def trace(text: str) -> None:
    _message(Verbosity.TRACE, f"trace: {text}")
