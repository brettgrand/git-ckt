"""Command-line entry point: global flags and command registration."""

import sys
from importlib.metadata import version as package_version
from typing import Annotated

import typer

from git_ckt import output
from git_ckt.commands import derive, kernel, upstream
from git_ckt.errors import CktError
from git_ckt.output import Verbosity

PROG = "git ckt"

app = typer.Typer(
    help="Work with Canonical Kernel Team (CKT) git repositories.",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)


app.command("derive")(derive.derive)
app.add_typer(kernel.app, name="kernel")
app.add_typer(upstream.app, name="upstream")


@app.callback()
def global_options(
    quiet: Annotated[bool, typer.Option("--quiet", help="Show only errors.")] = False,
    brief: Annotated[
        bool, typer.Option("--brief", help="Show only key messages (default).")
    ] = False,
    verbose: Annotated[bool, typer.Option("--verbose", help="Show intermediate steps.")] = False,
    verbosity: Annotated[
        Verbosity | None, typer.Option("--verbosity", help="Set the verbosity level.")
    ] = None,
) -> None:
    levels = [
        level
        for enabled, level in (
            (quiet, Verbosity.QUIET),
            (brief, Verbosity.BRIEF),
            (verbose, Verbosity.VERBOSE),
            (verbosity is not None, verbosity),
        )
        if enabled
    ]
    if len(levels) > 1:
        raise typer.BadParameter(
            "--quiet, --brief, --verbose and --verbosity are mutually exclusive"
        )
    output.set_verbosity(levels[0] if levels else Verbosity.BRIEF)


@app.command("help")
def show_help(
    command: Annotated[list[str] | None, typer.Argument(help="Command to describe.")] = None,
) -> None:
    """Show help for commands."""
    app([*(command or []), "--help"], prog_name=PROG)


@app.command("version")
def show_version() -> None:
    """Show the release version."""
    typer.echo(package_version("git-ckt"))


def main() -> None:
    try:
        app(prog_name=PROG)
    except CktError as e:
        output.error(str(e))
        sys.exit(e.exit_code)
