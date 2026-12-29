"""git ckt derive: start a new repository from the objects of an existing one."""

import shutil
from pathlib import Path
from typing import Annotated

import typer

from git_ckt import git, output
from git_ckt.commands.common import prepare_reference
from git_ckt.errors import CktError

# The name in the new repository for the "origin" of its parent.
PARENT_REMOTE = "parent"
# Not a valid repository, so that git refuses to push there.
NO_PUSH_URL = "no-push"


def derive(
    parent: Annotated[
        Path, typer.Argument(metavar="parent", help="Existing repository to derive from.")
    ],
    path: Annotated[
        Path, typer.Argument(metavar="path", help="Where to create the new repository.")
    ],
    origin: Annotated[
        str | None,
        typer.Option(
            "--origin",
            metavar="URL",
            help='Repository of the new project, to set as "origin". Left unset if omitted.',
        ),
    ] = None,
    keep_remotes: Annotated[
        bool,
        typer.Option(
            "--keep-remotes",
            help="Use the same remotes as the parent, to fetch from and push to the same "
            "repositories.",
        ),
    ] = False,
) -> None:
    """Create a repository that shares the objects of an existing one.

    It starts at the commit and branch checked out in the parent. Nothing is
    downloaded. The parent has to stay in place, as the new repository depends
    on it.

    The "origin" of the parent becomes a remote called "parent", which can be
    fetched from but not pushed to.
    """
    if origin and keep_remotes:
        raise typer.BadParameter("--origin and --keep-remotes are mutually exclusive")
    create_derived(parent, path, origin=origin, keep_remotes=keep_remotes)


def create_derived(
    parent: Path, path: Path, *, origin: str | None = None, keep_remotes: bool = False
) -> None:
    """Create a repository at path that shares the objects of parent, and report on it."""
    if not git.is_repository(parent):
        raise CktError(f"cannot derive from {parent}: not the root of a git working tree")
    if not git.can_reference(parent):
        raise CktError(f"cannot derive from {parent}: it is a shallow clone or a linked worktree")
    if path.exists():
        raise CktError(f"cannot create {path}: already exists")
    commit = git.run("rev-parse", "--verify", "HEAD^{commit}", cwd=parent)

    prepare_reference(parent, path)
    try:
        _create(parent, path, commit, origin=origin, keep_remotes=keep_remotes)
    except BaseException:
        # Also when interrupted: do not leave half a repository behind.
        shutil.rmtree(path, ignore_errors=True)
        raise
    branch = git.run("branch", "--show-current", cwd=path) or "detached HEAD"
    output.info(f"Created {path.resolve()} at {commit[:12]} ({branch}).")
    if not origin and not keep_remotes:
        output.info('Set the repository of the new project with "git remote add origin <url>".')


def _create(
    parent: Path, path: Path, commit: str, *, origin: str | None, keep_remotes: bool
) -> None:
    object_format = git.run("rev-parse", "--show-object-format", cwd=parent)
    git.run("init", f"--object-format={object_format}", "--", str(path))
    git.borrow_objects(path, parent)
    branch = git.run("branch", "--show-current", cwd=parent)

    if keep_remotes:
        for key, value in git.local_config(parent):
            # The settings of the current branch are its upstream.
            if key.startswith("remote.") or (branch and key.startswith(f"branch.{branch}.")):
                git.run("config", "--add", key, value, cwd=path)
        _copy_refs(parent, path, "refs/remotes/", "refs/remotes/")
    else:
        # The new branch gets no upstream, as "git push" would go there.
        if origin:
            git.run("remote", "add", "--", "origin", origin, cwd=path)
        # A derived parent may have no repository of its own yet, but it has a parent too.
        source = "origin" if "origin" in git.remotes(parent) else PARENT_REMOTE
        _add_parent_remote(parent, path, source)
        _copy_refs(parent, path, f"refs/remotes/{source}/", f"refs/remotes/{PARENT_REMOTE}/")
    _copy_refs(parent, path, "refs/tags/", "refs/tags/")

    checkout = ["--no-track", "-B", branch, commit] if branch else ["--detach", commit]
    if not git.run_visibly("checkout", "--quiet", *checkout, cwd=path):
        raise CktError(f"cannot check out {commit} in {path}")


def _add_parent_remote(parent: Path, path: Path, source: str) -> None:
    """Add a remote of the parent as PARENT_REMOTE, without a way to push to it."""
    prefix = f"remote.{source}."
    config = [(k, v) for k, v in git.local_config(parent) if k.startswith(prefix)]
    for key, value in config:
        setting = key.removeprefix(prefix)
        if setting in ("push", "pushurl"):
            continue
        if setting == "fetch":
            value = value.replace(f":refs/remotes/{source}/", f":refs/remotes/{PARENT_REMOTE}/")
        git.run("config", "--add", f"remote.{PARENT_REMOTE}.{setting}", value, cwd=path)
    if config:
        git.run("config", f"remote.{PARENT_REMOTE}.pushurl", NO_PUSH_URL, cwd=path)


def _copy_refs(parent: Path, path: Path, source: str, target: str) -> None:
    """Copy the refs below a prefix. All of their objects are already there."""
    refspec = f"+{source}*:{target}*"
    git.run("fetch", "--quiet", "--no-tags", str(parent.resolve()), refspec, cwd=path)
    # Fetching turns symbolic refs, such as origin/HEAD, into ordinary ones.
    symrefs = git.run("for-each-ref", "--format=%(refname) %(symref)", source, cwd=parent)
    for line in symrefs.splitlines():
        name, _, destination = line.partition(" ")
        if destination.startswith(source):
            new_name = target + name.removeprefix(source)
            git.run("symbolic-ref", new_name, target + destination.removeprefix(source), cwd=path)
