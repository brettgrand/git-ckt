import io

import pytest
import yaml

from git_ckt import git, series
from git_ckt.commands.derive import create_derived


@pytest.fixture
def series_file(tmp_path, monkeypatch):
    """A kernel-series.yaml pointing at local repositories, with an empty CWD."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")

    def repo(name, parent=None):
        path = tmp_path / "remotes" / name
        path.mkdir(parents=True)
        git.run("init", "--initial-branch=main", cwd=path)
        if parent:
            git.run("pull", parent, "main", cwd=path)
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        git.run(*identity, "commit", "--allow-empty", "-m", name, cwd=path)
        git.run("branch", "master-next", cwd=path)
        return str(path)

    data = {
        "defaults": {"assets": {}},
        "26.04": {
            "codename": "resolute",
            "sources": {
                "linux": {
                    "packages": {
                        "linux": {
                            "repo": [repo("linux"), "master-next"],
                            "repo-push": ["git@example.com:linux", "master-next"],
                        },
                        "linux-meta": {"type": "meta", "repo": [repo("meta")]},
                        "linux-generate": {"type": "generate"},
                    },
                    "snaps": {
                        "pc-kernel": {"repo": [repo("snaps"), "master-next"]},
                        "pi-kernel": {"repo": [str(tmp_path / "remotes/snaps"), "main"]},
                    },
                },
                "linux-amd-embedded": {
                    "derived-from": ["26.04", "linux"],
                    "packages": {
                        "linux-amd-embedded": {
                            "repo": [
                                "file://" + repo("amd", str(tmp_path / "remotes/linux")),
                                "master-next",
                            ],
                            "repo-push": ["git@example.com:amd", "other"],
                        }
                    },
                },
            },
        },
        "5.10": {"codename": "breezy"},
    }
    path = tmp_path / "series.yaml"
    path.write_text(yaml.safe_dump(data))
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    return path


@pytest.fixture
def clone(ckt, series_file):
    def invoke(name, *args):
        return ckt("kernel", "clone", name, *args, "--series-file", str(series_file))

    return invoke


def cloned(root):
    return sorted(str(p.parent.relative_to(root)) for p in root.rglob(".git"))


@pytest.mark.parametrize("name", ["resolute", "26.04"])
def test_lists_kernels(clone, name):
    assert clone(name)[:2] == (0, "linux\nlinux-amd-embedded\n")


def test_empty_series(clone):
    assert clone("breezy") == (0, "", "No kernels in breezy.\n")


def test_clones_all_packages_with_remotes(clone, tmp_path):
    assert clone("26.04", "linux", "amd-embedded")[0] == 0
    root = tmp_path / "cwd" / "resolute"
    assert cloned(root) == [
        "linux-amd-embedded/linux",
        "linux/linux",
        "linux/meta",
        "linux/snaps/pc-kernel",
        "linux/snaps/pi-kernel",
    ]

    main = root / "linux" / "linux"
    assert git.run("branch", "--show-current", cwd=main) == "master-next"
    assert git.run("remote", "get-url", "origin", cwd=main) == str(tmp_path / "remotes/linux")
    assert git.run("remote", "get-url", "--push", "origin", cwd=main) == "git@example.com:linux"
    assert git.run("branch", "--show-current", cwd=root / "linux" / "meta") == "main"


def test_push_branch_differs(clone, tmp_path):
    clone("resolute", "amd-embedded")
    path = tmp_path / "cwd/resolute/linux-amd-embedded/linux"
    push = git.run("config", "remote.origin.push", cwd=path)
    assert push == "refs/heads/master-next:refs/heads/other"


def test_packages_and_output(clone, tmp_path):
    assert clone("resolute", "linux", "--packages", "meta", "--output", "out")[0] == 0
    assert cloned(tmp_path / "cwd") == ["out/linux/meta"]


def borrows_from(path):
    alternates = path / ".git/objects/info/alternates"
    return alternates.read_text().split() if alternates.exists() else []


def test_derived_kernel_shares_parent_objects(clone, tmp_path):
    # The parent is cloned first, whatever the order of the arguments.
    code, _, err = clone("resolute", "amd-embedded", "linux", "--packages", "linux")
    assert code == 0
    assert "Sharing objects of resolute/linux/linux" in err
    parent = tmp_path / "cwd/resolute/linux/linux"
    child = tmp_path / "cwd/resolute/linux-amd-embedded/linux"
    assert borrows_from(child) == [str(parent / ".git/objects")]
    assert git.run("config", "gc.pruneExpire", cwd=parent) == "never"
    assert git.run("rev-list", "--count", "HEAD", cwd=child) == "2"
    git.run("fsck", "--strict", cwd=child)


def test_documented_way_to_stop_sharing(clone, tmp_path):
    clone("resolute", "linux", "amd-embedded", "--packages", "linux")
    child = tmp_path / "cwd/resolute/linux-amd-embedded/linux"
    git.run("repack", "-a", "-d", cwd=child)
    (child / ".git/objects/info/alternates").unlink()
    (tmp_path / "cwd/resolute/linux").rename(tmp_path / "moved")
    git.run("fsck", "--strict", cwd=child)
    assert git.run("rev-list", "--count", "HEAD", cwd=child) == "2"


def test_shares_with_existing_parent(clone, tmp_path):
    clone("resolute", "linux", "--packages", "linux")
    clone("resolute", "amd-embedded")
    assert borrows_from(tmp_path / "cwd/resolute/linux-amd-embedded/linux")


def test_standalone(clone, tmp_path):
    clone("resolute", "linux", "amd-embedded", "--standalone")
    root = tmp_path / "cwd/resolute"
    assert not borrows_from(root / "linux-amd-embedded/linux")
    assert "pruneexpire" not in git.run("config", "--list", "--local", cwd=root / "linux/linux")


def test_finds_upstream_further_up(clone, tmp_path, monkeypatch):
    mainline = tmp_path / "cwd/upstream/linux/torvalds/linux"
    git.run("clone", str(tmp_path / "remotes/linux"), str(mainline))
    (tmp_path / "cwd/ubuntu").mkdir()
    monkeypatch.chdir(tmp_path / "cwd/ubuntu")
    assert clone("resolute", "linux", "--packages", "linux")[0] == 0
    kernel = tmp_path / "cwd/ubuntu/resolute/linux/linux"
    assert borrows_from(kernel) == [str(mainline / ".git/objects")]


@pytest.mark.parametrize("inside", [False, True])
def test_shares_with_upstream_without_a_parent(clone, tmp_path, monkeypatch, inside):
    mainline = tmp_path / "cwd/upstream/linux/torvalds/linux"
    git.run("clone", str(tmp_path / "remotes/linux"), str(mainline))
    series_directory = tmp_path / "cwd/resolute"
    if inside:
        series_directory.mkdir()
        monkeypatch.chdir(series_directory)
    assert clone("." if inside else "resolute", "linux", "amd-embedded")[0] == 0
    kernel = series_directory / "linux/linux"
    assert borrows_from(kernel) == [str(mainline / ".git/objects")]
    assert borrows_from(series_directory / "linux-amd-embedded/linux") == [
        str(kernel / ".git/objects")
    ]
    assert not borrows_from(series_directory / "linux/meta")


def test_shallow_parent_is_not_shared(clone, tmp_path):
    parent = tmp_path / "cwd/resolute/linux/linux"
    git.run("clone", "--depth=1", f"file://{tmp_path}/remotes/amd", str(parent))
    assert clone("resolute", "amd-embedded")[0] == 0
    assert not borrows_from(tmp_path / "cwd/resolute/linux-amd-embedded/linux")


def test_ancestors():
    def source(name, *parents):
        return series.Source(name, [], list(parents))

    sources = [
        source("linux"),
        source("gcp", ("26.04", "linux")),
        source("gke", ("26.04", "gcp")),
        source("rt", ("26.04", "linux")),
        source("multi", ("26.04", "gke"), ("26.04", "rt")),
        source("hwe", ("26.10", "linux")),
        source("loop", ("26.04", "loop")),
    ]
    resolute = series.Series("26.04", "resolute", {s.name: s for s in sources})

    def ancestors(name):
        return [s.name for s in resolute.ancestors(resolute.sources[name])]

    assert ancestors("linux") == []
    assert ancestors("gke") == ["gcp", "linux"]
    assert ancestors("multi") == ["gke", "rt", "gcp", "linux"]
    assert ancestors("hwe") == []
    assert ancestors("loop") == []


@pytest.mark.parametrize(
    ("derived_from", "parents"),
    [
        (None, []),
        (["26.04", "linux"], [("26.04", "linux")]),
        ([["24.04", "a"], ["24.04", "b"]], [("24.04", "a"), ("24.04", "b")]),
    ],
)
def test_derived_from_formats(derived_from, parents):
    assert series._source("x", {"derived-from": derived_from}).parents == parents


def test_snaps_only(clone, tmp_path):
    assert clone("resolute", "linux", "--packages", "snaps")[0] == 0
    snaps = tmp_path / "cwd/resolute/linux/snaps"
    assert cloned(tmp_path / "cwd/resolute") == ["linux/snaps/pc-kernel", "linux/snaps/pi-kernel"]
    assert git.run("branch", "--show-current", cwd=snaps / "pc-kernel") == "master-next"
    assert git.run("branch", "--show-current", cwd=snaps / "pi-kernel") == "main"


@pytest.mark.parametrize("name", ["resolute", "26.04"])
def test_series_from_current_directory(clone, tmp_path, monkeypatch, name):
    directory = tmp_path / "cwd" / name
    directory.mkdir()
    monkeypatch.chdir(directory)
    assert clone(".")[:2] == (0, "linux\nlinux-amd-embedded\n")
    code, _, err = clone(".", "linux", "amd-embedded", "--packages", "linux")
    assert code == 0
    assert cloned(directory) == ["linux-amd-embedded/linux", "linux/linux"]
    assert borrows_from(directory / "linux-amd-embedded/linux")
    assert f"into {directory}." in err


def test_series_from_current_directory_with_output(clone, tmp_path, monkeypatch):
    directory = tmp_path / "cwd/resolute"
    directory.mkdir()
    monkeypatch.chdir(directory)
    assert clone(".", "linux", "--packages", "meta", "--output", "../out")[0] == 0
    assert cloned(tmp_path / "cwd") == ["out/linux/meta"]


def test_current_directory_is_not_a_series(clone):
    code, _, err = clone(".", "linux")
    assert code == 1
    assert 'the current directory "cwd" is not named after a series' in err


def test_existing_clone_is_skipped(clone):
    clone("resolute", "linux", "--packages", "meta")
    code, _, err = clone("resolute", "linux")
    assert code == 0
    assert "resolute/linux/meta already exists" in err
    assert "Cloned 3 of 4 repositories" in err


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("bogus",), 'cannot find series "bogus"'),
        (("defaults",), 'cannot find series "defaults"'),
        (("resolute", "linux", "bogus"), 'cannot find kernel "bogus" in resolute'),
        (("resolute", "linux", "--packages", "generate"), "available types are linux, meta, snaps"),
    ],
)
def test_bad_arguments_clone_nothing(clone, tmp_path, args, message):
    code, out, err = clone(*args)
    assert (code, out) == (1, "")
    assert message in err
    assert not list((tmp_path / "cwd").iterdir())


def test_reads_published_file_by_default(ckt, series_file, monkeypatch):
    content = series_file.read_bytes()

    def urlopen(url, timeout):
        assert url == series.KERNEL_SERIES_URL
        return io.BytesIO(content)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    assert ckt("kernel", "clone", "resolute")[1] == "linux\nlinux-amd-embedded\n"


def test_unreadable_series_file(ckt):
    code, _, err = ckt("kernel", "clone", "resolute", "--series-file", "/nonexistent")
    assert code == 1
    assert err.startswith("error: cannot read /nonexistent")


IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@example.com")


def commit(path, message):
    git.run(*IDENTITY, "commit", "--allow-empty", "-m", message, cwd=path)
    return git.run("rev-parse", "HEAD", cwd=path)


@pytest.fixture
def update(ckt, series_file):
    def invoke(verb, name, *args):
        return ckt("kernel", verb, name, *args, "--series-file", str(series_file))

    return invoke


@pytest.fixture
def meta(clone, tmp_path):
    """A clone of linux-meta that is one commit behind its remote: (path, old, new)."""
    clone("resolute", "linux", "--packages", "meta,snaps")
    path = tmp_path / "cwd/resolute/linux/meta"
    return path, git.run("rev-parse", "HEAD", cwd=path), commit(tmp_path / "remotes/meta", "new")


def heads(path):
    return git.run("rev-parse", "HEAD", "@{upstream}", cwd=path).split()


def test_fetch_leaves_local_branch(update, meta):
    path, old, new = meta
    code, _, err = update("fetch", "resolute")
    assert code == 0
    assert "Fetched 3 of 3 repositories." in err
    assert heads(path) == [old, new]


def test_pull_fast_forwards(update, meta):
    path, _, new = meta
    assert update("pull", "resolute")[0] == 0
    assert heads(path) == [new, new]


def test_update_from_series_directory(update, meta, monkeypatch):
    path, _, new = meta
    monkeypatch.chdir(path.parent.parent)
    assert update("pull", ".", "linux", "--packages", "meta")[0] == 0
    assert heads(path) == [new, new]


def test_pull_leaves_diverged_branch_and_continues(update, meta, tmp_path, monkeypatch):
    path, _, new = meta
    # User settings must not turn the pull into a merge or rebase.
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "pull.rebase")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "true")
    mine = commit(path, "mine")
    snap_head = commit(tmp_path / "remotes/snaps", "new snap")
    code, _, err = update("pull", "resolute")
    assert code == 1
    assert "Pulled 2 of 3 repositories." in err
    assert "error: cannot pull resolute/linux/meta\n" in err
    assert heads(path) == [mine, new]
    assert snap_head in heads(path.parent / "snaps/pi-kernel")


def test_update_with_output(update, clone, tmp_path):
    clone("resolute", "linux", "--packages", "meta", "--output", "out")
    assert update("fetch", "resolute", "--output", "out")[0] == 0


@pytest.mark.parametrize("verb", ["fetch", "pull"])
@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("amd-embedded",), "linux-amd-embedded: not cloned in"),
        (("linux", "--packages", "linux"), "linux (linux): not cloned in"),
        (("--packages", "meta,mta"), 'package type "mta": none cloned in'),
        (("--output", "elsewhere"), "no resolute kernels cloned in"),
        (("bogus",), 'cannot find kernel "bogus"'),
    ],
)
def test_update_errors(update, meta, verb, args, message):
    code, _, err = update(verb, "resolute", *args)
    assert code == 1
    assert message in err
    assert "repositories." not in err


@pytest.fixture
def linux(clone, tmp_path):
    clone("resolute", "linux", "--packages", "linux")
    return tmp_path / "cwd/resolute/linux/linux"


@pytest.mark.parametrize("name", ["new-kernel", "linux-new-kernel"])
def test_derive(update, linux, tmp_path, name):
    code, _, err = update("derive", "resolute", "linux", name)
    assert code == 0
    assert "Sharing objects of resolute/linux/linux with resolute/linux-new-kernel/linux." in err
    path = tmp_path / "cwd/resolute/linux-new-kernel/linux"
    assert borrows_from(path) == [str(linux / ".git/objects")]
    assert git.run("branch", "--show-current", cwd=path) == "master-next"
    assert git.run("rev-parse", "HEAD", cwd=path) == git.run("rev-parse", "HEAD", cwd=linux)
    assert git.run("remote", cwd=path) == "parent"
    assert git.run("remote", "get-url", "parent", cwd=path) == str(tmp_path / "remotes/linux")
    # Updating the series leaves the new kernel alone.
    assert "Pulled 1 of 1 repositories." in update("pull", "resolute")[2]


def test_derive_inside_series_with_origin(update, linux, tmp_path, monkeypatch):
    series_directory = tmp_path / "cwd/resolute"
    monkeypatch.chdir(series_directory)
    assert update("derive", ".", "linux", "new", "--origin", "git@example.com:new")[0] == 0
    path = series_directory / "linux-new/linux"
    assert git.run("remote", "get-url", "origin", cwd=path) == "git@example.com:new"


def test_derive_with_output(update, clone, tmp_path):
    clone("resolute", "linux", "--packages", "linux", "--output", "out")
    assert update("derive", "resolute", "linux", "new", "--output", "out")[0] == 0
    assert (tmp_path / "cwd/out/linux-new/linux/.git").exists()


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("amd-embedded", "new"), "cannot derive from linux-amd-embedded: not cloned in"),
        (("bogus", "new"), 'cannot find kernel "bogus"'),
        (("linux", "amd-embedded"), "linux-amd-embedded: already a kernel in resolute"),
        (("linux", "linux"), "linux: already a kernel in resolute"),
        (("linux", "../new"), 'cannot use "../new" as a kernel name'),
        (("linux", "New"), 'cannot use "New" as a kernel name'),
    ],
)
def test_derive_errors(update, linux, args, message):
    before = sorted(linux.parent.parent.rglob("*"))
    code, _, err = update("derive", "resolute", *args)
    assert code == 1
    assert message in err
    assert sorted(linux.parent.parent.rglob("*")) == before


def test_derive_twice(update, linux):
    update("derive", "resolute", "linux", "new")
    code, _, err = update("derive", "resolute", "linux", "new")
    assert code == 1
    assert "resolute/linux-new/linux: already exists" in err


@pytest.fixture
def status(update):
    """Run kernel status and return its rows by tree, checking the exit code."""

    def invoke(*args, name="resolute"):
        code, out, _ = update("status", name, *args, "--no-headers")
        assert code == 0
        return {row[0]: row[1:] for row in map(str.split, out.splitlines())}

    return invoke


def test_status(status, update, clone, linux, tmp_path):
    clone("resolute", "linux", "amd-embedded")
    update("derive", "resolute", "linux", "new")
    root = tmp_path / "cwd/resolute"
    commit(root / "linux/meta", "mine")
    commit(tmp_path / "remotes/snaps", "new")
    git.run("fetch", cwd=root / "linux/snaps/pi-kernel")
    (root / "linux-new/linux/untracked file").touch()
    assert status() == {
        "linux/linux": ["master-next", "0", "0", "0", "-", "shared"],
        "linux/meta": ["main", "1", "0", "0", "-", "unpushed"],
        "linux/snaps/pc-kernel": ["master-next", "0", "0", "0", "-", "-"],
        "linux/snaps/pi-kernel": ["main", "0", "1", "0", "-", "-"],
        "linux-amd-embedded/linux": ["master-next", "0", "0", "0", "linux/linux", "-"],
        "linux-new/linux": ["master-next", "0", "0", "1", "linux/linux", "derived"],
    }


def test_status_filters(status, update, clone, linux, tmp_path, monkeypatch):
    clone("resolute", "linux", "amd-embedded")
    update("derive", "resolute", "linux", "new")
    assert list(status("new", "amd-embedded")) == ["linux-amd-embedded/linux", "linux-new/linux"]
    assert list(status("linux", "--packages", "meta,snaps")) == [
        "linux/meta",
        "linux/snaps/pc-kernel",
        "linux/snaps/pi-kernel",
    ]
    # Still marked as shared if the borrower is filtered out.
    assert status("linux", "--packages", "linux")["linux/linux"][-1] == "shared"
    monkeypatch.chdir(tmp_path / "cwd/resolute")
    assert list(status("new", name=".")) == ["linux-new/linux"]
    code, _, err = update("status", ".", "bogus")
    assert code == 1
    assert 'cannot find kernel "bogus"' in err


def test_status_notes(status, update, linux, tmp_path):
    (linux / "file").write_text("x")
    git.run("add", "file", cwd=linux)
    git.run(*IDENTITY, "stash", cwd=linux)
    git.run("checkout", "--detach", cwd=linux)
    git.run("config", "gc.pruneExpire", "never", cwd=linux)
    row = ["(detached)", "-", "-", "0", "-", "maybe-shared,stashes"]
    assert status()["linux/linux"] == row

    update("derive", "resolute", "linux", "new")
    linux.rename(tmp_path / "moved")
    row = ["-", "-", "-", "-", "linux/linux", "derived,broken"]
    assert status() == {"linux-new/linux": row}


def test_status_shows_trees_outside_the_series(status, linux, tmp_path, monkeypatch):
    git.borrow_objects(linux, tmp_path / "remotes/amd")
    assert status()["linux/linux"][4] == str(tmp_path / "remotes/amd")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert status()["linux/linux"][4] == "~/remotes/amd"


def test_status_changes_nothing(status, linux):
    def snapshot():
        return {p: p.stat().st_mtime_ns for p in linux.rglob("*")}

    before = snapshot()
    status()
    assert snapshot() == before


def test_status_table(update, linux, monkeypatch):
    out = update("status", "resolute")[1]
    assert out == (
        "TREE         BRANCH       AHEAD  BEHIND  CHANGES  SHARES  NOTES\n"
        "linux/linux  master-next  0      0       0        -       -\n"
    )


def test_status_without_clones(update, monkeypatch):
    # Scripts always get the headers, and people get a message.
    assert update("status", "resolute")[:2] == (
        0,
        "TREE  BRANCH  AHEAD  BEHIND  CHANGES  SHARES  NOTES\n",
    )
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    code, out, err = update("status", "resolute")
    assert (code, out) == (0, "")
    assert "No matching trees in" in err


def test_fetch_includes_derived(update, linux, tmp_path):
    root = tmp_path / "cwd/resolute"
    remote = str(tmp_path / "remotes/linux")
    project = str(tmp_path / "project")
    update("derive", "resolute", "linux", "a-new", "--origin", remote)
    # Derived from a derived one, and sorting before it.
    git.run("clone", "--bare", remote, project)
    create_derived(root / "linux-a-new/linux", root / "linux-a/linux", origin=project)
    git.run("switch", "master-next", cwd=tmp_path / "remotes/linux")
    new = commit(tmp_path / "remotes/linux", "new")

    code, _, err = update("fetch", "resolute")
    assert code == 0
    order = [line.split()[-1] for line in err.splitlines() if line.startswith("Fetch ")]
    assert order == [f"resolute/{n}/linux" for n in ("linux", "linux-a-new", "linux-a")]
    for name in ("linux-a-new", "linux-a"):
        path = root / name / "linux"
        assert git.run("rev-parse", "parent/master-next", cwd=path) == new
        assert git.run("rev-parse", "HEAD", cwd=path) != new
    # From its own repository too.
    git.run("rev-parse", "--verify", "origin/master-next", cwd=root / "linux-a/linux")


def test_fetch_only_a_derived_kernel(update, linux, tmp_path):
    update("derive", "resolute", "linux", "new")
    for args in (("new",), ("linux-new", "--packages", "linux")):
        code, _, err = update("fetch", "resolute", *args)
        assert code == 0
        assert "Fetched 1 of 1 repositories." in err
    assert update("fetch", "resolute", "bogus")[0] == 1
    assert update("pull", "resolute", "new")[0] == 1


def test_fetch_tree_without_remotes(update, linux, tmp_path):
    git.run("init", str(tmp_path / "cwd/resolute/linux-mine/linux"))
    assert update("fetch", "resolute")[0] == 0


def test_status_compares_derived_kernel_with_parent(status, update, linux, tmp_path):
    update("derive", "resolute", "linux", "new")
    path = tmp_path / "cwd/resolute/linux-new/linux"
    commit(path, "one")
    commit(path, "two")
    git.run("switch", "master-next", cwd=tmp_path / "remotes/linux")
    commit(tmp_path / "remotes/linux", "parent work")
    update("fetch", "resolute", "new")
    assert status("new")["linux-new/linux"][:3] == ["master-next", "2", "1"]

    # An upstream branch of its own comes first.
    git.run("init", "--bare", str(tmp_path / "project"))
    git.run("remote", "add", "origin", str(tmp_path / "project"), cwd=path)
    git.run("push", "-u", "origin", "master-next", cwd=path)
    assert status("new")["linux-new/linux"][:3] == ["master-next", "0", "0"]

    git.run("switch", "-c", "topic", cwd=path)
    git.run("update-ref", "refs/remotes/parent/topic/one", "HEAD", cwd=path)
    assert status("new")["linux-new/linux"][:3] == ["topic", "-", "-"]
