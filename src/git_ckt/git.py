"""Thin wrapper around the git executable."""

import shlex
import subprocess
from pathlib import Path

from git_ckt import output
from git_ckt.errors import CktError, GitError


def run(*args: str, cwd: Path | None = None) -> str:
    """Run git and return its stdout without the trailing newline.

    Raises GitError if git exits with a non-zero status.
    """
    output.debug(shlex.join(["git", *args]))
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            encoding="utf-8",
            # Kernel history contains commits that are not valid UTF-8.
            errors="surrogateescape",
        )
    except OSError as e:
        raise CktError(f"cannot run git: {e}") from e
    if result.returncode != 0:
        raise GitError(args, result.returncode, result.stderr)
    return result.stdout.rstrip("\n")


def toplevel() -> Path:
    """Return the root of the current working tree."""
    return Path(run("rev-parse", "--show-toplevel"))
