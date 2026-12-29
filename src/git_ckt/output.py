"""User-facing messages, filtered by verbosity and written to stderr.

Command results belong on stdout: print those with typer.echo().
"""

import os
import sys
from collections.abc import Iterable, Sequence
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


def table(
    headers: Sequence[str],
    rows: Iterable[Sequence[str]],
    *,
    show_headers: bool = True,
    empty: str,
) -> None:
    """Print a table to stdout, or a message to stderr if it has no rows."""
    rows = list(rows)
    if not rows and sys.stdout.isatty():
        info(empty)
        return
    widths = [max(map(len, column)) for column in zip(headers, *rows, strict=True)]

    def line(cells: Sequence[str]) -> str:
        padded = (cell.ljust(width) for cell, width in zip(cells, widths, strict=True))
        return "  ".join(padded).rstrip()

    if show_headers:
        # typer.echo() drops the style if stdout is not a terminal.
        typer.echo(
            line(headers) if os.environ.get("NO_COLOR") else typer.style(line(headers), bold=True)
        )
    for row in rows:
        typer.echo(line(row))
