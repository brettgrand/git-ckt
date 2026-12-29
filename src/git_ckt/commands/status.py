"""Describe the state of the clones in a series directory."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from git_ckt import git
from git_ckt.commands.derive import PARENT_REMOTE
from git_ckt.series import SNAP_TYPE, Series

HEADERS = ("TREE", "BRANCH", "AHEAD", "BEHIND", "CHANGES", "SHARES", "NOTES")
NONE = "-"


def find_trees(root: Path) -> Iterator[Path]:
    """Yield the clones in a series directory, including those of kernels not in the series."""
    for kernel in _directories(root):
        for path in _directories(kernel):
            if git.is_repository(path):
                yield path
            elif path.name == SNAP_TYPE:
                yield from filter(git.is_repository, _directories(path))


def describe(
    root: Path, trees: list[Path], all_trees: list[Path], series: Series
) -> list[tuple[str, ...]]:
    """Return a table row for each of the trees."""
    lenders = {lender for tree in all_trees for lender in git.lenders(tree)}
    # Checking for changes in a kernel tree takes a while, mostly waiting for the disk.
    with ThreadPoolExecutor(max_workers=8) as executor:
        return list(executor.map(lambda tree: _describe(root, tree, lenders, series), trees))


def _describe(root: Path, tree: Path, all_lenders: set[Path], series: Series) -> tuple[str, ...]:
    name = tree.relative_to(root)
    lenders = git.lenders(tree)
    shares = ",".join(_display(lender, root) for lender in lenders) or NONE
    notes = []
    if name.parts[0] not in series.sources:
        notes.append("derived")
    if tree.resolve() in all_lenders:
        notes.append("shared")
    elif ("gc.pruneexpire", "never") in git.local_config(tree):
        # Set when lending objects, but the borrower may be anywhere, or gone.
        notes.append("maybe-shared")

    if not all(git.is_repository(lender) for lender in lenders):
        return (str(name), NONE, NONE, NONE, NONE, shares, ",".join([*notes, "broken"]))

    status = git.status(tree)
    ahead, behind = status.ahead, status.behind
    if ahead is None:
        # Without an upstream branch, show how a derived kernel compares with its parent.
        parent = git.ahead_behind(tree, f"refs/remotes/{PARENT_REMOTE}/{status.branch}")
        ahead, behind = parent or (None, None)
    if git.has_unpushed_commits(tree):
        notes.append("unpushed")
    if status.stashes:
        notes.append("stashes")
    return (
        str(name),
        status.branch,
        NONE if ahead is None else str(ahead),
        NONE if behind is None else str(behind),
        str(status.changes),
        shares,
        ",".join(notes) or NONE,
    )


def _display(path: Path, root: Path) -> str:
    """Shorten a path: relative to the series directory, or to the home directory."""
    if path.is_relative_to(root.resolve()):
        return str(path.relative_to(root.resolve()))
    if path.is_relative_to(Path.home()):
        return f"~/{path.relative_to(Path.home())}"
    return str(path)


def _directories(path: Path) -> list[Path]:
    return sorted(p for p in path.iterdir() if p.is_dir()) if path.is_dir() else []
