"""Bring derived kernels up to date with their parent."""

import sys
from enum import StrEnum
from pathlib import Path

import typer

from git_ckt import git, output
from git_ckt.commands.derive import PARENT_REMOTE


class Action(StrEnum):
    REBASE = "rebase"
    MERGE = "merge"
    SKIP = "skip"


def pull(path: Path, action: Action | None) -> bool | None:
    """Update a clone, asking what to do about the parent if no action is given.

    Returns whether it succeeded, or None if it was skipped.
    """
    remotes = git.remotes(path)
    if PARENT_REMOTE not in remotes:
        if "origin" in remotes:
            return git.pull(path)
        output.warning(f"{path} has no remote to pull from, skipping")
        return None

    operation = git.operation_in_progress(path)
    if operation:
        output.error(f"{path} has a {operation} in progress")
        return False
    if not git.fetch(path, all_remotes=True):
        return False
    status = git.status(path)

    # First the repository of the kernel itself, where others may have pushed to.
    if status.behind and not status.upstream.startswith(f"{PARENT_REMOTE}/"):
        if not git.run_visibly("merge", "--ff-only", status.upstream, cwd=path):
            return False

    parent = f"{PARENT_REMOTE}/{status.branch}"
    counts = git.ahead_behind(path, f"refs/remotes/{parent}")
    if counts is None:
        output.warning(f"{path} is on {status.branch}, which its parent does not have, skipping")
        return None
    behind = counts[1]
    if not behind:
        output.info(f"Already up to date with {parent}.")
        return True

    own = git.count_own_commits(path, f"refs/remotes/{parent}")
    output.info(f"{parent} has {behind} new commits. {path} has {own} of its own.")
    if action is None:
        action = _ask(path, published=status.ahead is not None)
    if action is Action.SKIP:
        return None
    return _apply(path, action, parent)


def _ask(path: Path, published: bool) -> Action:
    if not sys.stdin.isatty():
        output.warning(f"skipping {path}: use --derived to rebase or merge without being asked")
        return Action.SKIP
    if published:
        output.info("It has been pushed before, so a rebase needs a forced push afterwards.")
    while True:
        answer = typer.prompt("Rebase, merge or skip?", default=Action.REBASE.value, err=True)
        matches = [a for a in Action if answer and a.startswith(answer.strip().lower())]
        if len(matches) == 1:
            return matches[0]


def _apply(path: Path, action: Action, parent: str) -> bool:
    if action is Action.REBASE:
        # The parent may have been rebased. The fork point tells its old commits, which must
        # not be applied again, from those of the derived kernel.
        done = git.run_visibly("rebase", "--fork-point", parent, cwd=path)
    else:
        done = git.run_visibly("merge", "--no-edit", parent, cwd=path)
    if not done and git.operation_in_progress(path):
        output.warning(
            f"resolve the conflicts in {path}, and then run "
            f'"git {action} --continue" there, or "git {action} --abort" to undo it'
        )
    return done
