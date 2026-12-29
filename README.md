# git-ckt

A git subcommand for working with Canonical Kernel Team (CKT) repositories.

## Install

    uv tool install --editable .

This puts `git-ckt` on your `PATH`, which git then exposes as `git ckt`.

## Usage

    git ckt help
    git ckt help <command>
    git ckt version

Git intercepts `git ckt --help` and looks for a man page, so use `git ckt help`.
`git ckt <command> --help` works as normal.

Global flags go before the command: `--quiet`, `--brief` (default), `--verbose`,
or `--verbosity <level>`, which also accepts `debug` and `trace`.

### Cloning kernels

    git ckt kernel clone <series> [<kernel>...] [--packages <type>,...] [--output <path>]

`<series>` is a version or codename from
[kernel-series.yaml](https://kernel.ubuntu.com/info/kernel-series.yaml).

    git ckt kernel clone resolute                         # list the available kernels
    git ckt kernel clone resolute linux                   # everything for the generic kernel
    git ckt kernel clone 26.04 linux amd-embedded         # the leading "linux-" is optional
    git ckt kernel clone resolute linux --packages linux,meta

Inside a directory named after a series, use `.` as the series to clone straight
into that directory:

    cd resolute
    git ckt kernel clone . linux-aws                      # into ./linux-aws

Each package goes into `<output>/<kernel>/<type>`, where `<output>` defaults to
the codename and the kernel tree itself has the type `linux`. Snaps go into
`<output>/<kernel>/snaps/<snap>`, and `--packages snaps` selects all of them:

    resolute/linux/linux
    resolute/linux/meta
    resolute/linux/snaps/pc-kernel
    resolute/linux-amd-embedded/linux

`origin` fetches from the `repo` field and pushes to `repo-push`, if there is one.
Kernel trees [share objects](#shared-objects) with related clones where possible.

Directories that already exist on disk are skipped. Use `--series-file <path>` to
read a local copy of `kernel-series.yaml`.

### Updating clones

    git ckt kernel fetch <series> [<kernel>...] [--packages <type>,...] [--output <path>]
    git ckt kernel pull <series> [<kernel>...] [--packages <type>,...] [--output <path>]

Both work on what is already cloned, and update all of it if no kernel is given:

    git ckt kernel fetch resolute                         # everything cloned for resolute
    git ckt kernel pull . linux aws --packages linux      # two kernel trees, from inside resolute

`fetch` only updates the remote-tracking branches. For
[derived kernels](#starting-a-new-kernel), it updates those of all remotes, so
`parent` is up to date too.

`pull` also fast-forwards the branch that is checked out. It does not merge or
rebase clones, so a branch that has diverged, for example because the remote was
rebased, is reported and left unchanged.

For a derived kernel whose parent has new commits, `pull` asks whether to rebase
onto the same branch of the parent, merge it, or skip the kernel. To answer in
advance, use `--derived rebase`, `--derived merge` or `--derived skip`. Without a
terminal to ask on, it skips. Conflicts are left for you to resolve in the tree.

A failure in one repository does not stop the others.

If you cloned with `--output <path>`, give the same path here.

### Checking the state of clones

    git ckt kernel status <series> [<kernel>...] [--packages <type>,...] [--output <path>]

This lists the trees in a series directory, including derived kernels:

    TREE                    BRANCH       AHEAD  BEHIND  CHANGES  SHARES       NOTES
    linux/linux             master-next  0      12      0        -            shared
    linux-new-kernel/linux  master-next  2      12      3        linux/linux  derived,unpushed

- `AHEAD` and `BEHIND` compare with the upstream branch as of the last fetch. For
  a derived kernel without one, they compare with the same branch of `parent`.
- `CHANGES` counts changed and untracked files.
- `SHARES` is the tree whose [objects are shared](#shared-objects).
- `NOTES`:
  - `derived`: not a kernel in the series.
  - `shared`: other trees in the series directory depend on it, so do not move or
    delete it.
  - `maybe-shared`: it has been shared with a tree somewhere else, which may still
    depend on it.
  - `unpushed`: has commits on local branches that are in no remote branch.
  - `stashes`: has stashed changes.
  - `broken`: the tree it shares with is gone.

Nothing is fetched or changed. Use `--no-headers` in scripts.

### Starting a new kernel

    git ckt kernel derive <series> <parent> <name> [--origin <url>] [--output <path>]

This starts a derivative of a kernel that is already cloned, next to it in the
series directory:

    git ckt kernel derive resolute linux new-kernel       # resolute/linux-new-kernel/linux

It works like [`git ckt derive`](#deriving-a-new-tree): the new tree shares the
objects of its parent, `origin` is the repository of the new kernel, and the
remote `parent` follows the repository of the parent kernel. Only the kernel tree
is created, not the other packages.

To follow the parent kernel, use [`kernel pull`](#updating-clones).

### Upstream repositories

    git ckt upstream clone <project> <repo>... [--branches <name>,...] [--output <path>]
    git ckt upstream pull [<project> [<repo>...]] [--output <path>]
    git ckt upstream push <project> <repo>... [--output <path>]

These work with the repositories on [git.kernel.org](https://git.kernel.org/).
`<project>` is the first part of the path after `pub/scm`, and `<repo>` is the
rest, without `.git`. For the project `linux`, `kernel/git` is implied:

    git ckt upstream clone linux torvalds/linux           # linux/kernel/git/torvalds/linux.git
    git ckt upstream clone utils util-linux/util-linux    # utils/util-linux/util-linux.git
    git ckt upstream clone linux/security vulns           # linux/security/vulns.git

Each repository goes into `<output>/<project>/<repo>`, where `<output>` defaults
to `upstream`, for example `upstream/linux/torvalds/linux`.

Some repositories have many branches with a lot of history of their own. Use
`--branches` to fetch only some, and check out the first:

    git ckt upstream clone linux stable/linux --branches linux-6.18.y,linux-6.12.y

Later pulls stay limited to those. Use `git remote set-branches --add origin
<branch>` in the clone to add another.

`pull` only fast-forwards, and updates everything cloned if no project or
repository is given. `push` pushes the branch that is checked out, over SSH to
`gitolite.kernel.org`, which needs a kernel.org account.

### Deriving a new tree

    git ckt derive <parent> <path> [--origin <url> | --keep-remotes]

This creates a repository at `<path>` to start a new project in, without cloning
a whole tree again. It shares the objects of `<parent>`, any existing clone:

    git ckt derive resolute/linux/linux ~/work/my-kernel --origin git@example.com:me/my-kernel

The new repository starts at the commit and branch that are checked out in the
parent, and has the same tags. Uncommitted changes and other local branches stay
in the parent. From then on the two are separate, except for the
[shared objects](#shared-objects).

`origin` is the repository of the new project. Without `--origin`, add it later
with `git remote add origin <url>`. Push the first time with
`git push -u origin <branch>`.

The `origin` of the parent, or its own `parent` if it has no `origin`, becomes the
remote `parent`. Use it to follow the
parent, for example with `git fetch parent`. Pushing to it is disabled.

Use `--keep-remotes` to work on the same project as the parent instead, with the
same remotes and upstream branch.

### Shared objects

Kernel trees are large, so a new clone shares the objects of a related one that
is already on disk, and only downloads what is missing:

- `kernel clone` uses the nearest kernel in the same series that the new one
  derives from, for example `linux` for `linux-aws`. If there is none, it uses
  `upstream/linux/torvalds/linux` next to the series directory, or in the closest
  directory above it that has one.
- `upstream clone` uses a repository under `<output>` that kernel.org lists as
  having the same history, preferably `linux/torvalds/linux`.

Within one command, the trees that others can share with are cloned first. A
clone that shares objects needs the other tree to stay intact:

- Do not move or delete the tree it shares with.
- Do not run `git gc --prune=now` or `git prune` in it. Automatic cleanup is safe,
  as `gc.pruneExpire` is set to `never` there.

Use `--standalone` for full, independent clones. To make an existing clone
independent, run `git repack -a -d` in it and then delete
`.git/objects/info/alternates`.

## Development

    uv run pytest
    uv run ruff check

To add a command, create `src/git_ckt/commands/<name>.py` with a plain typer
function and register it in `src/git_ckt/cli.py`:

    app.command("<name>")(<module>.<function>)

Commands that act on a series belong in `src/git_ckt/commands/kernel.py`.

- Run git through `git_ckt.git.run()`, which logs the command at debug level.
- Raise `CktError("cannot ...")` for expected failures.
- Print results to stdout, and messages through `git_ckt.output` (stderr).

## License

Copyright 2026 Canonical Ltd.

Licensed under the GNU General Public License, version 3 only. See
[LICENSE](LICENSE).
