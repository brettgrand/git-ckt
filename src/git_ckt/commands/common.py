"""Helpers shared by the commands."""

from collections.abc import Callable
from pathlib import Path

from git_ckt import output
from git_ckt.errors import CktError


def run_on_clones(
    verb: str, done: str, action: Callable[[Path], bool], targets: list[Path]
) -> None:
    """Run an action on every clone, carrying on past failures and reporting them at the end."""
    failed = []
    for path in targets:
        output.info(f"{verb.capitalize()} {path}")
        if not action(path):
            failed.append(path)
    output.info(f"{done} {len(targets) - len(failed)} of {len(targets)} repositories.")
    if failed:
        raise CktError(f"cannot {verb} {', '.join(map(str, failed))}")
