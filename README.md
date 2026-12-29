# git-ckt

A git subcommand for working with Canonical Kernel Team (CKT) repositories.

## Install

    uv tool install --editable .

This puts `git-ckt` on your `PATH`, which git then exposes as `git ckt`.

## Usage

    git ckt help
    git ckt help <command>
    git ckt version

Git intercepts `git ckt --help` and looks for a man page, so use `git ckt help`.
`git ckt <command> --help` works as normal.

Global flags go before the command: `--quiet`, `--brief` (default), `--verbose`,
or `--verbosity <level>`, which also accepts `debug` and `trace`.

## Development

    uv run pytest
    uv run ruff check

To add a command, create `src/git_ckt/commands/<name>.py` with a plain typer
function and register it in `src/git_ckt/cli.py`:

    app.command("<name>")(<module>.<function>)

- Run git through `git_ckt.git.run()`, which logs the command at debug level.
- Raise `CktError("cannot ...")` for expected failures.
- Print results to stdout, and messages through `git_ckt.output` (stderr).
