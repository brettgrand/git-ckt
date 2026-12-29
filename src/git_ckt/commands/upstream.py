"""git ckt upstream <command>: work with the repositories on git.kernel.org."""

import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

import typer

from git_ckt import git, korg, output
from git_ckt.commands.common import (
    MAINLINE,
    UPSTREAM_DIRECTORY,
    prepare_reference,
    run_on_clones,
    split_list,
)
from git_ckt.errors import CktError

FETCH_URL = "git://git.kernel.org/pub/scm"
# git.kernel.org is read-only: pushes go to the server behind it.
PUSH_URL = "ssh://git@gitolite.kernel.org/pub/scm"

# Nearly all repositories of this project are in one subdirectory, so it is left out.
LINUX_PROJECT = "linux"
LINUX_PREFIX = "linux/kernel/git"

app = typer.Typer(help="Work with the repositories on git.kernel.org.", no_args_is_help=True)

_PROJECT_HELP = (
    'First part of the repository path after "pub/scm", e.g. "linux" or "utils". '
    '"linux" stands for "linux/kernel/git".'
)
Project = Annotated[str, typer.Argument(metavar="project", help=_PROJECT_HELP)]
Repos = Annotated[
    list[str],
    typer.Argument(metavar="repos", help='Rest of the repository path, e.g. "torvalds/linux".'),
]
OutputPath = Annotated[
    Path,
    typer.Option(
        "--output", metavar="PATH", help="Directory that holds the clones.", show_default=True
    ),
]


@app.callback()
def upstream() -> None:
    pass


@app.command()
def clone(
    project: Project,
    repos: Repos,
    branches: Annotated[
        str | None,
        typer.Option(
            "--branches",
            metavar="NAME,...",
            help='Fetch only these branches, e.g. "linux-6.18.y,linux-6.12.y", and check out '
            "the first. Fetches every branch if omitted.",
        ),
    ] = None,
    output_path: OutputPath = UPSTREAM_DIRECTORY,
    standalone: Annotated[
        bool,
        typer.Option(
            "--standalone",
            help="Clone in full, instead of sharing objects with a related repository "
            "that is already cloned.",
        ),
    ] = False,
) -> None:
    """Clone repositories into <output>/<project>/<repo>."""
    only_branches = split_list(branches) if branches is not None else []
    if "" in only_branches:
        raise CktError(f'cannot use "{branches}" as a list of branches')
    project = _clean(project)
    remote_directory = LINUX_PREFIX if project == LINUX_PROJECT else project
    targets = {
        output_path / project / repo: f"{remote_directory}/{repo}.git"
        for repo in map(_clean, repos)
    }
    missing = [path for path in targets if not path.exists()]
    for path in targets:
        if path not in missing:
            output.warning(f"{path} already exists, skipping")
    # Mainline goes first, as the best one for the others to share objects with.
    missing.sort(key=lambda path: path != output_path / MAINLINE)

    for path in missing if only_branches else ():
        found = git.remote_branches(f"{FETCH_URL}/{targets[path]}", only_branches)
        for name in only_branches:
            if name not in found:
                raise CktError(f'cannot find branch "{name}" in {targets[path]}')

    # There is nothing to share with if this is the only clone.
    can_share = len(missing) > 1 or (missing and any(_find_clones(output_path)))
    fork_groups = _load_fork_groups() if can_share and not standalone else {}
    for path in missing:
        remote_path = targets[path]
        reference = _find_reference(output_path, fork_groups, remote_path)
        if reference:
            prepare_reference(reference, path)
        git.clone(
            f"{FETCH_URL}/{remote_path}",
            path,
            config={"remote.origin.pushurl": f"{PUSH_URL}/{remote_path}"},
            only_branches=only_branches,
            reference=reference,
        )
    cloned = len(missing)
    output.info(f"Cloned {cloned} of {len(targets)} repositories into {output_path.resolve()}.")


@app.command()
def pull(
    project: Annotated[
        str | None,
        typer.Argument(metavar="project", help=f"{_PROJECT_HELP} Updates every clone if omitted."),
    ] = None,
    repos: Annotated[
        list[str] | None,
        typer.Argument(
            metavar="repos",
            help='Rest of the repository path, e.g. "torvalds/linux". '
            "Updates every clone of the project if omitted.",
        ),
    ] = None,
    output_path: OutputPath = UPSTREAM_DIRECTORY,
) -> None:
    """Fetch and fast-forward the current branches of clones.

    Branches that have diverged from their remote are reported and left unchanged.
    """
    if project and repos:
        targets = _named_clones("pull", output_path, project, repos)
    else:
        root = output_path / _clean(project) if project else output_path
        targets = list(_find_clones(root))
        if not targets:
            raise CktError(f"cannot pull: no repositories cloned in {root.resolve()}")
    run_on_clones("pull", "Pulled", git.pull, targets)


@app.command()
def push(project: Project, repos: Repos, output_path: OutputPath = UPSTREAM_DIRECTORY) -> None:
    """Push the current branches of clones to kernel.org."""
    targets = _named_clones("push", output_path, project, repos)
    run_on_clones("push", "Pushed", git.push, targets)


def _clean(path: str) -> str:
    """Validate part of a repository path and drop any surrounding slashes and ".git"."""
    cleaned = path.strip("/").removesuffix(".git")
    parts = cleaned.split("/")
    if not all(re.fullmatch(r"[\w.+~-]+", part) and part.strip(".") for part in parts):
        raise CktError(f'cannot use "{path}" as a repository path')
    return cleaned


def _load_fork_groups() -> dict[str, str]:
    try:
        return korg.load_fork_groups()
    except CktError as e:
        # Sharing only saves time and space, so do without it.
        output.warning(f"{e}: cloning in full")
        return {}


def _find_reference(root: Path, fork_groups: dict[str, str], remote_path: str) -> Path | None:
    """Return an existing clone with the same history as a remote, preferably mainline."""
    group = fork_groups.get(remote_path)
    if group is None:
        return None
    candidates = [
        path
        for path in _find_clones(root)
        if fork_groups.get(_remote_path(path)) == group
        # Git limits how deeply clones can depend on each other, so keep it to one level.
        and not git.borrows_objects(path)
        and git.can_reference(path)
    ]
    mainline = root / MAINLINE
    return mainline if mainline in candidates else next(iter(candidates), None)


def _remote_path(path: Path) -> str:
    """Return the path below pub/scm that a clone was made from."""
    # The directory does not tell, as "kernel/git" is left out of it.
    url = git.run("config", "--default", "", "remote.origin.url", cwd=path)
    return url.removeprefix(f"{FETCH_URL}/")


def _named_clones(verb: str, root: Path, project: str, repos: list[str]) -> list[Path]:
    targets = list(dict.fromkeys(root / _clean(project) / _clean(repo) for repo in repos))
    for path in targets:
        if not git.is_repository(path):
            raise CktError(f"cannot {verb} {path}: not cloned")
    return targets


def _find_clones(root: Path) -> Iterator[Path]:
    for directory, subdirectories, _ in os.walk(root):
        path = Path(directory)
        if git.is_repository(path):
            # Kernel trees are large, and a clone does not contain others.
            subdirectories.clear()
            yield path
        subdirectories.sort()
