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


def clone(
    url: str,
    path: Path,
    *,
    branch: str | None,
    config: dict[str, str],
    reference: Path | None = None,
) -> None:
    """Clone a repository, leaving git to report its own progress and errors.

    The config is set in the new repository before anything is fetched. With a
    reference, the new repository borrows objects from that one for good.
    """
    args = ["clone"]
    if output.is_quiet():
        args.append("--quiet")
    if branch:
        args.append(f"--branch={branch}")
    if reference:
        args.append(f"--reference={reference}")
    args += [f"--config={key}={value}" for key, value in config.items()]
    args += ["--", url, str(path)]
    output.debug(shlex.join(["git", *args]))
    try:
        result = subprocess.run(["git", *args])
    except OSError as e:
        raise CktError(f"cannot run git: {e}") from e
    if result.returncode != 0:
        raise CktError(f"cannot clone {url} (exit status {result.returncode})")


def can_reference(path: Path) -> bool:
    """Whether git accepts the repository at path as a clone reference."""
    # Linked worktrees, where .git is a file, and shallow clones are refused.
    return (path / ".git").is_dir() and run(
        "rev-parse", "--is-shallow-repository", cwd=path
    ) == "false"


def keep_unreachable_objects(path: Path) -> None:
    """Stop automatic gc from deleting objects that other clones may borrow."""
    run("config", "gc.pruneExpire", "never", cwd=path)


def toplevel() -> Path:
    """Return the root of the current working tree."""
    return Path(run("rev-parse", "--show-toplevel"))
