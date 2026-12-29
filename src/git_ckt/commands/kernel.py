"""git ckt kernel <command>: act on the kernels of an Ubuntu series."""

from pathlib import Path
from typing import Annotated

import typer

from git_ckt import git, output
from git_ckt.errors import CktError, SeriesNotFoundError
from git_ckt.series import MAIN_TYPE, Package, Series, Source, load_series

app = typer.Typer(help="Work with the kernels of an Ubuntu series.", no_args_is_help=True)

SeriesName = Annotated[
    str,
    typer.Argument(
        metavar="series",
        help='Series version or codename, e.g. "26.04" or "resolute", or "." to use the '
        "name of the current directory.",
    ),
]

SeriesFile = Annotated[
    Path | None,
    typer.Option(
        "--series-file",
        metavar="PATH",
        help="Read a local kernel-series.yaml instead of the published one.",
    ),
]


@app.callback()
def kernel() -> None:
    # Without a callback, typer would collapse a group that has a single command.
    pass


@app.command()
def clone(
    series_name: SeriesName,
    kernels: Annotated[
        list[str] | None,
        typer.Argument(
            help='Kernels to clone. The leading "linux-" is optional. '
            "Lists the available kernels if omitted.",
        ),
    ] = None,
    packages: Annotated[
        str | None,
        typer.Option(
            "--packages",
            metavar="TYPE,...",
            help='Package types to clone, e.g. "linux,meta,signed", where "linux" is the '
            'kernel tree itself and "snaps" is all of its snaps. Clones everything if omitted.',
        ),
    ] = None,
    output_path: Annotated[
        Path | None,
        typer.Option(
            "--output",
            metavar="PATH",
            help="Directory to clone into. Defaults to the series codename, or to the current "
            'directory if the series is ".".',
        ),
    ] = None,
    standalone: Annotated[
        bool,
        typer.Option(
            "--standalone",
            help="Clone kernel trees in full, instead of sharing objects with a parent kernel "
            "that is already cloned.",
        ),
    ] = False,
    series_file: SeriesFile = None,
) -> None:
    """Clone kernel source packages and snaps into <output>/<kernel>/<type>."""
    series = _load_series(series_name, series_file)
    if not kernels:
        for name in series.sources:
            typer.echo(name)
        if not series.sources:
            output.info(f"No kernels in {series.codename}.")
        return

    # Resolve everything first, so that a typo does not surface after a long clone.
    types = None if packages is None else [t.strip() for t in packages.split(",")]
    root = output_path or Path("." if series_name == "." else series.codename)
    # Parents go first, so that the kernels derived from them can share their objects.
    sources = sorted(map(series.find_source, kernels), key=lambda s: len(series.ancestors(s)))
    targets = {
        root / source.name / package.directory: (source, package)
        for source in sources
        for package in _select_packages(source, types)
    }

    cloned = 0
    for path, (source, package) in targets.items():
        if path.exists():
            output.warning(f"{path} already exists, skipping {package.name}")
            continue
        reference = None
        if package.type == MAIN_TYPE and not standalone:
            reference = _find_reference(series, source, root)
        _clone_package(package, path, reference)
        cloned += 1
    output.info(f"Cloned {cloned} of {len(targets)} repositories into {root.resolve()}.")


def _load_series(name: str, path: Path | None) -> Series:
    if name != ".":
        return load_series(name, path)
    directory = Path.cwd().name
    try:
        return load_series(directory, path)
    except SeriesNotFoundError as e:
        raise CktError(
            f'cannot use "." as the series: the current directory "{directory}" '
            "is not named after a series"
        ) from e


def _select_packages(source: Source, types: list[str] | None) -> list[Package]:
    """Return the packages of the given types, or all that have a repository."""
    cloneable = [p for p in source.packages if p.repo]
    available = list(dict.fromkeys(p.type for p in cloneable))
    if not cloneable:
        raise CktError(f"cannot clone {source.name}: no repositories defined")
    if types is None:
        return cloneable
    for package_type in types:
        if package_type not in available:
            raise CktError(
                f'cannot clone package type "{package_type}" of {source.name}: '
                f"available types are {', '.join(available)}"
            )
    return [p for p in cloneable if p.type in types]


def _find_reference(series: Series, source: Source, root: Path) -> Path | None:
    """Return the kernel tree of the nearest ancestor that is already cloned."""
    for ancestor in series.ancestors(source):
        path = root / ancestor.name / MAIN_TYPE
        if git.can_reference(path):
            return path
    return None


def _clone_package(package: Package, path: Path, reference: Path | None) -> None:
    repo, push = package.repo, package.repo_push
    config = {}
    if push:
        config["remote.origin.pushurl"] = push.url
        if repo.branch and push.branch and repo.branch != push.branch:
            config["remote.origin.push"] = f"refs/heads/{repo.branch}:refs/heads/{push.branch}"
    else:
        output.verbose(f"No push repository defined for {package.name}.")
    if reference:
        output.info(f"Sharing objects of {reference} with {path}.")
        git.keep_unreachable_objects(reference)
    git.clone(repo.url, path, branch=repo.branch, config=config, reference=reference)
