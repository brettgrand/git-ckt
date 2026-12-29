import gzip
import io
import json

import pytest

from git_ckt import git, korg
from git_ckt.commands import upstream
from git_ckt.errors import CktError

IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@example.com")


def commit(path, message):
    git.run(*IDENTITY, "commit", "--allow-empty", "-m", message, cwd=path)
    return head(path)


def head(path, ref="HEAD"):
    return git.run("rev-parse", ref, cwd=path)


@pytest.fixture
def server(tmp_path, monkeypatch):
    """Bare repositories in place of git.kernel.org, with an empty CWD."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    root = tmp_path / "server"
    seed = tmp_path / "seed"
    git.run("init", "--initial-branch=master", str(seed))
    commit(seed, "first")
    for name in (
        "linux/kernel/git/torvalds/linux",
        "linux/kernel/git/stable/linux",
        "linux/kernel/git/next/linux-next",
        "linux/security/vulns",
        "utils/dash/dash",
    ):
        git.run("clone", "--bare", str(seed), str(root / f"{name}.git"))
    monkeypatch.setattr(upstream, "FETCH_URL", f"file://{root}")
    monkeypatch.setattr(upstream, "PUSH_URL", str(root))
    kernels = ("torvalds/linux", "stable/linux", "next/linux-next")
    groups = {f"linux/kernel/git/{name}.git": "kernel" for name in kernels}
    monkeypatch.setattr(korg, "load_fork_groups", lambda: groups)
    (tmp_path / "cwd").mkdir()
    monkeypatch.chdir(tmp_path / "cwd")
    return root


def advance(server, tmp_path):
    """Add a commit to the torvalds/linux remote."""
    seed = tmp_path / "seed"
    new = commit(seed, "new")
    git.run("push", str(server / "linux/kernel/git/torvalds/linux.git"), "master", cwd=seed)
    return new


@pytest.mark.parametrize(
    ("project", "repo", "remote"),
    [
        ("linux", "torvalds/linux", "linux/kernel/git/torvalds/linux.git"),
        ("linux", "/torvalds/linux.git", "linux/kernel/git/torvalds/linux.git"),
        ("linux/security", "vulns", "linux/security/vulns.git"),
        ("utils", "dash/dash", "utils/dash/dash.git"),
    ],
)
def test_clone_urls_and_path(ckt, monkeypatch, tmp_path, project, repo, remote):
    monkeypatch.chdir(tmp_path)
    calls = []
    monkeypatch.setattr(
        git, "clone", lambda url, path, config, **_: calls.append((url, path, config))
    )
    assert ckt("upstream", "clone", project, repo)[0] == 0
    [(url, path, config)] = calls
    assert url == f"git://git.kernel.org/pub/scm/{remote}"
    assert config == {"remote.origin.pushurl": f"ssh://git@gitolite.kernel.org/pub/scm/{remote}"}
    name = repo.strip("/").removesuffix(".git")
    assert str(path) == f"upstream/{project}/{name}"


def test_clone_and_skip_existing(ckt, server):
    assert ckt("upstream", "clone", "linux", "torvalds/linux")[0] == 0
    code, _, err = ckt("upstream", "clone", "linux", "torvalds/linux")
    assert code == 0
    assert "upstream/linux/torvalds/linux already exists, skipping" in err
    assert "Cloned 0 of 1 repositories" in err


def test_clone_missing_repository(ckt, server):
    code, _, err = ckt("upstream", "clone", "linux", "nobody/linux")
    assert code == 1
    assert f"error: cannot clone file://{server}/linux/kernel/git/nobody/linux.git" in err


@pytest.mark.parametrize("repo", ["../../etc", "a//b", "a b", "", "."])
def test_invalid_path(ckt, server, repo):
    code, _, err = ckt("upstream", "clone", "linux", repo)
    assert code == 1
    assert "as a repository path" in err


@pytest.mark.parametrize("args", [(), ("linux",), ("linux", "torvalds/linux")])
def test_pull(ckt, server, tmp_path, args):
    ckt("upstream", "clone", "linux", "torvalds/linux")
    ckt("upstream", "clone", "utils", "dash/dash")
    new = advance(server, tmp_path)
    code, _, err = ckt("upstream", "pull", *args)
    assert code == 0
    assert f"Pulled {1 if args else 2} of" in err
    assert head(tmp_path / "cwd/upstream/linux/torvalds/linux") == new


def test_push(ckt, server, tmp_path):
    ckt("upstream", "clone", "linux", "torvalds/linux", "--output", "out")
    mine = commit(tmp_path / "cwd/out/linux/torvalds/linux", "mine")
    assert ckt("upstream", "push", "linux", "torvalds/linux", "--output", "out")[0] == 0
    assert head(server / "linux/kernel/git/torvalds/linux.git", "master") == mine


def test_push_rejected(ckt, server, tmp_path):
    ckt("upstream", "clone", "linux", "torvalds/linux")
    new = advance(server, tmp_path)
    commit(tmp_path / "cwd/upstream/linux/torvalds/linux", "mine")
    code, _, err = ckt("upstream", "push", "linux", "torvalds/linux")
    assert code == 1
    assert "error: cannot push upstream/linux/torvalds/linux" in err
    assert head(server / "linux/kernel/git/torvalds/linux.git", "master") == new


def test_push_needs_a_repository(ckt, server):
    ckt("upstream", "clone", "linux", "torvalds/linux")
    assert ckt("upstream", "push")[0] == 2
    assert ckt("upstream", "push", "linux")[0] == 2


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("pull",), "cannot pull: no repositories cloned in"),
        (("pull", "linux", "torvalds/linux"), "linux/torvalds/linux: not cloned"),
        (("push", "linux", "torvalds/linux"), "linux/torvalds/linux: not cloned"),
    ],
)
def test_not_cloned(ckt, server, args, message):
    code, _, err = ckt("upstream", *args)
    assert code == 1
    assert message in err


def borrows_from(path):
    alternates = path / ".git/objects/info/alternates"
    return alternates.read_text().split() if alternates.exists() else []


def test_related_clones_share_with_mainline(ckt, server, tmp_path):
    # Mainline is cloned first, whatever the order of the arguments.
    code, _, err = ckt("upstream", "clone", "linux", "stable/linux", "torvalds/linux")
    assert code == 0
    assert "Sharing objects of upstream/linux/torvalds/linux with" in err
    assert ckt("upstream", "clone", "linux", "next/linux-next")[0] == 0
    root = tmp_path / "cwd/upstream/linux"
    mainline = root / "torvalds/linux"
    assert borrows_from(root / "stable/linux") == [str(mainline / ".git/objects")]
    assert borrows_from(root / "next/linux-next") == [str(mainline / ".git/objects")]
    assert not borrows_from(mainline)
    assert git.run("config", "gc.pruneExpire", cwd=mainline) == "never"
    git.run("fsck", "--strict", cwd=root / "stable/linux")


def test_shares_with_a_full_clone_without_mainline(ckt, server, tmp_path):
    ckt("upstream", "clone", "linux", "stable/linux", "next/linux-next")
    ckt("upstream", "clone", "linux", "torvalds/linux")
    root = tmp_path / "cwd/upstream/linux"
    # Not with next/linux-next, which depends on stable/linux itself.
    for name in ("next/linux-next", "torvalds/linux"):
        assert borrows_from(root / name) == [str(root / "stable/linux/.git/objects")]


def test_unrelated_clones_do_not_share(ckt, server, tmp_path):
    ckt("upstream", "clone", "linux", "torvalds/linux")
    ckt("upstream", "clone", "utils", "dash/dash")
    ckt("upstream", "clone", "linux/security", "vulns")
    for name in ("utils/dash/dash", "linux/security/vulns"):
        assert not borrows_from(tmp_path / "cwd/upstream" / name)


def test_standalone(ckt, server, tmp_path):
    ckt("upstream", "clone", "linux", "torvalds/linux", "stable/linux", "--standalone")
    assert not borrows_from(tmp_path / "cwd/upstream/linux/stable/linux")


def test_clones_in_full_without_fork_groups(ckt, server, tmp_path, monkeypatch):
    def fail():
        raise CktError("cannot read manifest")

    monkeypatch.setattr(korg, "load_fork_groups", fail)
    code, _, err = ckt("upstream", "clone", "linux", "torvalds/linux", "stable/linux")
    assert code == 0
    assert "warning: cannot read manifest: cloning in full" in err
    assert not borrows_from(tmp_path / "cwd/upstream/linux/stable/linux")


@pytest.mark.parametrize("content", [b"", b"junk", gzip.compress(b"junk"), gzip.compress(b"[]")])
def test_bad_manifest(monkeypatch, content):
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout: io.BytesIO(content))
    with pytest.raises(CktError):
        korg.load_fork_groups()


def test_load_fork_groups(monkeypatch):
    manifest = {
        "/pub/scm/a/b.git": {"forkgroup": "1", "symlinks": ["/pub/scm/a/old.git"]},
        "/pub/scm/c/d.git": {"forkgroup": None},
        "/pub/scm/e/f.git": {},
    }
    content = gzip.compress(json.dumps(manifest).encode())
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout: io.BytesIO(content))
    assert korg.load_fork_groups() == {"a/b.git": "1", "a/old.git": "1"}


@pytest.fixture
def stable(server, tmp_path):
    """A remote with branches a, b and c, each with a commit and a tag of its own."""
    seed = tmp_path / "seed"
    remote = str(server / "linux/kernel/git/stable/linux.git")
    for name in ("a", "b", "c"):
        git.run("switch", "-c", name, "master", cwd=seed)
        commit(seed, name)
        git.run(*IDENTITY, "tag", "-a", "-m", name, f"v{name}", cwd=seed)
        git.run("push", remote, name, f"v{name}", cwd=seed)
    git.run("switch", "master", cwd=seed)
    return remote


def refs(path, kind):
    return git.run("for-each-ref", "--format=%(refname:lstrip=-1)", kind, cwd=path).split()


def test_clone_some_branches(ckt, stable, tmp_path):
    ckt("upstream", "clone", "linux", "torvalds/linux")
    assert ckt("upstream", "clone", "linux", "stable/linux", "--branches", "b, a")[0] == 0
    path = tmp_path / "cwd/upstream/linux/stable/linux"
    assert git.run("branch", "--show-current", cwd=path) == "b"
    assert git.run("rev-parse", "--abbrev-ref", "@{upstream}", cwd=path) == "origin/b"
    assert refs(path, "refs/remotes") == ["a", "b"]
    assert refs(path, "refs/tags") == ["va", "vb"]
    assert borrows_from(path)

    # Later updates are limited to the same branches.
    seed = tmp_path / "seed"
    git.run("switch", "a", cwd=seed)
    new = commit(seed, "more")
    git.run("push", stable, "a", cwd=seed)
    assert ckt("upstream", "pull", "linux", "stable/linux")[0] == 0
    assert head(path, "origin/a") == new
    assert refs(path, "refs/remotes") == ["a", "b"]


@pytest.mark.parametrize("branches", ["missing", "a,missing"])
def test_clone_missing_branch(ckt, stable, tmp_path, branches):
    code, _, err = ckt("upstream", "clone", "linux", "stable/linux", "--branches", branches)
    assert code == 1
    assert 'cannot find branch "missing" in linux/kernel/git/stable/linux.git' in err
    assert not (tmp_path / "cwd/upstream/linux/stable/linux").exists()


@pytest.mark.parametrize("branches", ["", "a,,b"])
def test_clone_invalid_branches(ckt, stable, branches):
    code, _, err = ckt("upstream", "clone", "linux", "stable/linux", "--branches", branches)
    assert code == 1
    assert "as a list of branches" in err
