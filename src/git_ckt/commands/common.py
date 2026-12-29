"""Helpers shared by the commands."""

from collections.abc import Callable
from pathlib import Path

from git_ckt import git, output
from git_ckt.errors import CktError

# The upstream kernel tree, as cloned by "git ckt upstream clone linux torvalds/linux".
UPSTREAM_DIRECTORY = Path("upstream")
MAINLINE = Path("linux/torvalds/linux")


def split_list(value: str) -> list[str]:
    """Split the value of a comma-separated option, dropping duplicates."""
    return list(dict.fromkeys(item.strip() for item in value.split(",")))


def prepare_reference(reference: Path, path: Path) -> None:
    """Get a repository ready to lend its objects to a new clone at path."""
    output.info(f"Sharing objects of {reference} with {path}.")
    git.keep_unreachable_objects(reference)


def run_on_clones(
    verb: str, done: str, action: Callable[[Path], bool | None], targets: list[Path]
) -> None:
    """Run an action on every clone, carrying on past failures and reporting them at the end.

    The action returns whether it succeeded, or None if it skipped the clone.
    """
    failed = []
    skipped = 0
    for path in targets:
        output.info(f"{verb.capitalize()} {path}")
        result = action(path)
        if result is None:
            skipped += 1
        elif not result:
            failed.append(path)
    succeeded = len(targets) - len(failed) - skipped
    note = f" Skipped {skipped}." if skipped else ""
    output.info(f"{done} {succeeded} of {len(targets)} repositories.{note}")
    if failed:
        raise CktError(f"cannot {verb} {', '.join(map(str, failed))}")
