"""git ckt upstream <command>: work with the repositories on git.kernel.org."""

import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

import typer

from git_ckt import git, output
from git_ckt.commands.common import run_on_clones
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
DEFAULT_OUTPUT = Path("upstream")


@app.callback()
def upstream() -> None:
    pass


@app.command()
def clone(project: Project, repos: Repos, output_path: OutputPath = DEFAULT_OUTPUT) -> None:
    """Clone repositories into <output>/<project>/<repo>."""
    project = _clean(project)
    remote_directory = LINUX_PREFIX if project == LINUX_PROJECT else project
    targets = {
        output_path / project / repo: f"{remote_directory}/{repo}.git"
        for repo in map(_clean, repos)
    }
    cloned = 0
    for path, remote_path in targets.items():
        if path.exists():
            output.warning(f"{path} already exists, skipping")
            continue
        push_url = f"{PUSH_URL}/{remote_path}"
        git.clone(f"{FETCH_URL}/{remote_path}", path, config={"remote.origin.pushurl": push_url})
        cloned += 1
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
    output_path: OutputPath = DEFAULT_OUTPUT,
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
def push(project: Project, repos: Repos, output_path: OutputPath = DEFAULT_OUTPUT) -> None:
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
