"""git ckt kernel <command>: act on the kernels of an Ubuntu series."""

import re
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path
from typing import Annotated

import typer

from git_ckt import git, output
from git_ckt.commands import follow
from git_ckt.commands import status as tree_status
from git_ckt.commands.common import (
    MAINLINE,
    UPSTREAM_DIRECTORY,
    prepare_reference,
    run_on_clones,
    split_list,
)
from git_ckt.commands.derive import PARENT_REMOTE, create_derived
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

# Options of the commands that work on existing clones.
ClonedKernels = Annotated[
    list[str] | None,
    typer.Argument(
        metavar="kernels",
        help='Cloned kernels to act on. The leading "linux-" is optional. '
        "Acts on all of them if omitted.",
    ),
]
ClonedPackages = Annotated[
    str | None,
    typer.Option(
        "--packages",
        metavar="TYPE,...",
        help='Package types to act on, e.g. "linux,meta,snaps". Acts on all of them if omitted.',
    ),
]
ClonedPath = Annotated[
    Path | None,
    typer.Option(
        "--output",
        metavar="PATH",
        help='Directory that was given to "clone --output". Defaults to the series codename, '
        'or to the current directory if the series is ".".',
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
            "or upstream tree that is already cloned.",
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
    types = split_list(packages) if packages is not None else None
    root = output_path or _default_root(series_name, series)
    # Parents go first, so that the kernels derived from them can share their objects.
    sources = _parents_first(series, map(series.find_source, kernels))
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


@app.command()
def fetch(
    series_name: SeriesName,
    kernels: ClonedKernels = None,
    packages: ClonedPackages = None,
    output_path: ClonedPath = None,
    series_file: SeriesFile = None,
) -> None:
    """Fetch the remote branches of cloned and derived kernels.

    Local branches are left alone. Derived kernels are fetched from all of their
    remotes, including the one of their parent.
    """
    targets = _find_clones("fetch", series_name, kernels, packages, output_path, series_file)
    run_on_clones("fetch", "Fetched", _fetch, targets)


@app.command()
def pull(
    series_name: SeriesName,
    kernels: ClonedKernels = None,
    packages: ClonedPackages = None,
    derived: Annotated[
        follow.Action | None,
        typer.Option(
            "--derived",
            help="How to update derived kernels when their parent has new commits. "
            "Asks for each one if omitted.",
        ),
    ] = None,
    output_path: ClonedPath = None,
    series_file: SeriesFile = None,
) -> None:
    """Fetch and update the current branches of cloned and derived kernels.

    Cloned kernels are fast-forwarded. Branches that have diverged from their
    remote are reported and left unchanged.

    Derived kernels are rebased onto the same branch of their parent, or merged
    with it, after asking.
    """
    targets = _find_clones("pull", series_name, kernels, packages, output_path, series_file)
    run_on_clones("pull", "Pulled", lambda path: follow.pull(path, derived), targets)


@app.command()
def derive(
    series_name: SeriesName,
    parent: Annotated[
        str,
        typer.Argument(
            metavar="parent",
            help='Cloned kernel to derive from. The leading "linux-" is optional.',
        ),
    ],
    name: Annotated[
        str,
        typer.Argument(
            metavar="name", help='Name of the new kernel. The leading "linux-" is optional.'
        ),
    ],
    origin: Annotated[
        str | None,
        typer.Option(
            "--origin",
            metavar="URL",
            help='Repository of the new kernel, to set as "origin". Left unset if omitted.',
        ),
    ] = None,
    output_path: ClonedPath = None,
    series_file: SeriesFile = None,
) -> None:
    """Start a new kernel from a cloned one, in <output>/<name>/linux.

    The new tree shares the objects of its parent, and starts at the commit and
    branch checked out there. Nothing is downloaded.

    The "origin" of the parent becomes a remote called "parent", which can be
    fetched from but not pushed to.
    """
    series = _load_series(series_name, series_file)
    root = output_path or _default_root(series_name, series)
    source = series.find_source(parent)
    parent_path = root / source.name / MAIN_TYPE
    if not git.is_repository(parent_path):
        raise CktError(f"cannot derive from {source.name}: not cloned in {root.resolve()}")

    # The rules for the names of Debian source packages.
    if not re.fullmatch(r"[a-z0-9][a-z0-9+.-]+", name):
        raise CktError(f'cannot use "{name}" as a kernel name')
    if name != "linux" and not name.startswith("linux-"):
        name = f"linux-{name}"
    if name in series.sources:
        raise CktError(f"cannot create {name}: already a kernel in {series.codename}")
    create_derived(parent_path, root / name / MAIN_TYPE, origin=origin)


@app.command()
def status(
    series_name: SeriesName,
    kernels: ClonedKernels = None,
    packages: ClonedPackages = None,
    output_path: ClonedPath = None,
    no_headers: Annotated[
        bool, typer.Option("--no-headers", help="Leave out the column headers.")
    ] = False,
    series_file: SeriesFile = None,
) -> None:
    """Show the state of cloned and derived kernels.

    AHEAD and BEHIND compare with the upstream branch, as of the last fetch. For
    a derived kernel without one, they compare with the same branch of its parent.
    CHANGES counts changed and untracked files. SHARES is the tree whose objects
    are used, which has to stay in place.

    NOTES can be: "derived", not a kernel in the series; "shared", other trees
    listed here depend on it; "maybe-shared", trees elsewhere may depend on it;
    "unpushed", has commits that are in no remote branch; "stashes", has stashed
    changes; "broken", the tree it shares with is gone.
    """
    series = _load_series(series_name, series_file)
    root = output_path or _default_root(series_name, series)
    types = split_list(packages) if packages is not None else None
    all_trees = list(tree_status.find_trees(root))
    trees = all_trees
    if kernels:
        cloned = {tree.relative_to(root).parts[0] for tree in all_trees}
        wanted = set()
        for name in kernels:
            matches = [n for n in (name, f"linux-{name}") if n in cloned]
            if not matches:
                raise CktError(f'cannot find kernel "{name}" in {root.resolve()}')
            wanted.add(matches[0])
        trees = [tree for tree in trees if tree.relative_to(root).parts[0] in wanted]
    if types is not None:
        trees = [tree for tree in trees if tree.relative_to(root).parts[1] in types]
    output.table(
        tree_status.HEADERS,
        tree_status.describe(root, trees, all_trees, series),
        show_headers=not no_headers,
        empty=f"No matching trees in {root.resolve()}.",
    )


def _fetch(path: Path) -> bool:
    # By default, git only fetches from one remote.
    remotes = git.remotes(path)
    return git.fetch(path, all_remotes=PARENT_REMOTE in remotes or "origin" not in remotes)


def _add_derived(series: Series, root: Path) -> Series:
    """Return the series with the kernels on disk that are not a part of it."""
    packages: dict[str, list[Package]] = {}
    parents: dict[str, list[tuple[str, str]]] = {}
    for tree in tree_status.find_trees(root):
        kernel_name, package_type, *_ = tree.relative_to(root).parts
        if kernel_name in series.sources:
            continue
        packages.setdefault(kernel_name, []).append(Package(tree.name, package_type, None, None))
        parents.setdefault(kernel_name, []).extend(
            (series.name, lender.relative_to(root.resolve()).parts[0])
            for lender in git.lenders(tree)
            if lender.is_relative_to(root.resolve())
        )
    derived = {name: Source(name, packages[name], parents[name]) for name in packages}
    return replace(series, sources=series.sources | derived)


def _find_clones(
    verb: str,
    series_name: str,
    kernels: list[str] | None,
    packages: str | None,
    output_path: Path | None,
    series_file: Path | None,
) -> list[Path]:
    """Return the existing clones that match the arguments of a command."""
    series = _load_series(series_name, series_file)
    root = output_path or _default_root(series_name, series)
    types = split_list(packages) if packages is not None else None
    series = _add_derived(series, root)
    sources = map(series.find_source, kernels) if kernels else series.sources.values()

    targets: dict[Path, Package] = {}
    for source in _parents_first(series, sources):
        found = {
            root / source.name / package.directory: package
            for package in source.packages
            if (types is None or package.type in types)
            and git.is_repository(root / source.name / package.directory)
        }
        if kernels and not found:
            wanted = f"{source.name} ({packages})" if types else source.name
            raise CktError(f"cannot {verb} {wanted}: not cloned in {root.resolve()}")
        targets |= found
    if not targets and types is None:
        raise CktError(f"cannot {verb}: no {series.codename} kernels cloned in {root.resolve()}")
    for package_type in types or []:
        if package_type not in {p.type for p in targets.values()}:
            raise CktError(
                f'cannot {verb} package type "{package_type}": none cloned in {root.resolve()}'
            )
    return list(targets)


def _default_root(series_name: str, series: Series) -> Path:
    return Path("." if series_name == "." else series.codename)


def _parents_first(series: Series, sources: Iterable[Source]) -> list[Source]:
    return sorted(sources, key=lambda s: len(series.ancestors(s)))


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
    """Return the nearest kernel tree that is already cloned and has common history.

    That is an ancestor in the series, or else mainline in the closest "upstream"
    directory that is next to the series directory or further up.
    """
    candidates = [root / ancestor.name / MAIN_TYPE for ancestor in series.ancestors(source)]
    candidates += [
        directory / UPSTREAM_DIRECTORY / MAINLINE for directory in root.resolve().parents
    ]
    for path in candidates:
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
        prepare_reference(reference, path)
    git.clone(repo.url, path, branch=repo.branch, config=config, reference=reference)
