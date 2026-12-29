import pytest

from git_ckt import git
from git_ckt.errors import GitError

IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@example.com")


def commit(path, message):
    git.run(*IDENTITY, "commit", "--allow-empty", "-m", message, cwd=path)
    return git.run("rev-parse", "HEAD", cwd=path)


@pytest.fixture
def parent(tmp_path, monkeypatch):
    """A clone with a push URL, a second remote, two remote branches, a tag and a local commit."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.chdir(tmp_path)
    remote = tmp_path / "remote"
    git.run("init", "--initial-branch=master-next", str(remote))
    (remote / "Makefile").write_text("all:\n")
    git.run("add", "Makefile", cwd=remote)
    commit(remote, "first")
    git.run("branch", "topic/one", cwd=remote)
    git.run(*IDENTITY, "tag", "-a", "-m", "v1", "v1", cwd=remote)
    path = tmp_path / "trees/parent"
    git.run("clone", f"file://{remote}", str(path))
    git.run("config", "remote.origin.pushurl", "git@example.com:linux", cwd=path)
    git.run("remote", "add", "other", "https://example.com/other", cwd=path)
    commit(path, "local")
    return path


def refs(path, *kinds):
    return git.run("for-each-ref", "--format=%(refname) %(objectname)", *kinds, cwd=path)


def remotes(path):
    return [item for item in git.local_config(path) if item[0].startswith("remote.")]


@pytest.mark.parametrize("absolute", [False, True])
def test_keep_remotes(ckt, parent, tmp_path, absolute):
    child = tmp_path / "work/new"
    args = (str(parent), str(child)) if absolute else ("trees/parent", "work/new")
    code, _, err = ckt("derive", *args, "--keep-remotes")
    assert code == 0
    assert f"Created {child} at " in err
    assert (child / "Makefile").exists()
    assert git.run("status", "--porcelain", cwd=child) == ""
    for command in (
        ("rev-parse", "HEAD"),
        ("branch", "--show-current"),
        ("rev-parse", "--abbrev-ref", "@{upstream}"),
    ):
        assert git.run(*command, cwd=child) == git.run(*command, cwd=parent)
    assert remotes(child) == remotes(parent)
    shared = ("refs/remotes", "refs/tags")
    assert refs(child, *shared) == refs(parent, *shared)

    origin_head = ("symbolic-ref", "refs/remotes/origin/HEAD")
    assert git.run(*origin_head, cwd=child) == "refs/remotes/origin/master-next"

    alternates = child / ".git/objects/info/alternates"
    assert alternates.read_text() == f"{parent}/.git/objects\n"
    assert git.run("count-objects", cwd=child).startswith("0 objects")
    assert git.run("config", "gc.pruneExpire", cwd=parent) == "never"
    git.run("fsck", "--strict", cwd=child)


def test_parent_remote_is_fetch_only(ckt, parent, tmp_path):
    code, _, err = ckt("derive", "trees/parent", "child")
    assert code == 0
    assert "git remote add origin <url>" in err
    child = tmp_path / "child"
    assert remotes(child) == [
        ("remote.parent.url", f"file://{tmp_path}/remote"),
        ("remote.parent.fetch", "+refs/heads/*:refs/remotes/parent/*"),
        ("remote.parent.pushurl", "no-push"),
    ]
    assert refs(child, "refs/remotes") == refs(parent, "refs/remotes").replace(
        "refs/remotes/origin/", "refs/remotes/parent/"
    )
    assert refs(child, "refs/tags") == refs(parent, "refs/tags")
    head = git.run("symbolic-ref", "refs/remotes/parent/HEAD", cwd=child)
    assert head == "refs/remotes/parent/master-next"
    assert git.run("rev-parse", "HEAD", cwd=child) == git.run("rev-parse", "HEAD", cwd=parent)
    assert git.run("branch", "--show-current", cwd=child) == "master-next"
    assert not [key for key, _ in git.local_config(child) if key.startswith("branch.")]


@pytest.mark.parametrize("push", [(), ("parent",), ("parent", "master-next"), ("--all", "parent")])
def test_cannot_push_to_the_parent_repository(ckt, parent, tmp_path, push):
    git.run("config", "receive.denyCurrentBranch", "ignore", cwd=tmp_path / "remote")
    git.run("config", "--unset", "remote.origin.pushurl", cwd=parent)
    before = refs(tmp_path / "remote")
    ckt("derive", "trees/parent", "child")
    # The setting that makes a plain "git push" the most eager.
    git.run("config", "push.autoSetupRemote", "true", cwd=tmp_path / "child")
    with pytest.raises(GitError):
        git.run("push", *push, cwd=tmp_path / "child")
    assert refs(tmp_path / "remote") == before


def test_origin(ckt, parent, tmp_path):
    git.run("init", "--bare", "project")
    url = str(tmp_path / "project")
    code, _, err = ckt("derive", "trees/parent", "child", "--origin", url)
    assert code == 0
    assert "git remote add" not in err
    child = tmp_path / "child"
    git.run("push", "-u", "origin", "master-next", cwd=child)
    head = git.run("rev-parse", "HEAD", cwd=child)
    assert git.run("rev-parse", "master-next", cwd=tmp_path / "project") == head
    # The parent can still be followed.
    new = commit(tmp_path / "remote", "remote work")
    git.run("fetch", "parent", cwd=child)
    assert git.run("rev-parse", "parent/master-next", cwd=child) == new


def test_origin_excludes_keep_remotes(ckt, parent, tmp_path):
    assert ckt("derive", "trees/parent", "child", "--origin", "x", "--keep-remotes")[0] == 2
    assert not (tmp_path / "child").exists()


def test_relative_to_current_directory(ckt, parent, tmp_path, monkeypatch):
    monkeypatch.chdir(parent)
    assert ckt("derive", ".", "../child")[0] == 0
    assert (tmp_path / "trees/child/Makefile").exists()


def test_trees_are_separate(ckt, parent, tmp_path):
    before = refs(parent)
    ckt("derive", "trees/parent", "child")
    commit(tmp_path / "child", "new work")
    assert refs(parent) == before


def test_derive_from_derived(ckt, parent, tmp_path):
    ckt("derive", "trees/parent", "one")
    new = commit(tmp_path / "one", "one")
    assert ckt("derive", "one", "two")[0] == 0
    assert git.run("rev-parse", "HEAD", cwd=tmp_path / "two") == new


def test_detached_parent(ckt, parent, tmp_path):
    git.run("checkout", "--detach", "v1", cwd=parent)
    code, _, err = ckt("derive", "trees/parent", "child")
    assert code == 0
    assert "(detached HEAD)" in err
    assert git.run("branch", "--show-current", cwd=tmp_path / "child") == ""


def test_parent_without_remotes(ckt, parent, tmp_path):
    git.run("init", "plain")
    new = commit(tmp_path / "plain", "first")
    assert ckt("derive", "plain", "child")[0] == 0
    assert git.run("rev-parse", "HEAD", cwd=tmp_path / "child") == new
    assert remotes(tmp_path / "child") == []


def test_errors(ckt, parent, tmp_path):
    git.run("clone", "--depth=1", f"file://{tmp_path}/remote", "shallow")
    git.run("worktree", "add", str(tmp_path / "worktree"), cwd=parent)
    git.run("init", "empty")
    (tmp_path / "existing").mkdir()
    for source, target, message in (
        ("missing", "child", "not the root of a git working tree"),
        ("trees", "child", "not the root of a git working tree"),
        ("shallow", "child", "shallow clone"),
        ("worktree", "child", "linked worktree"),
        ("empty", "child", "cannot run"),
        ("trees/parent", "existing", "cannot create existing: already exists"),
    ):
        code, _, err = ckt("derive", source, target)
        assert (code, message in err) == (1, True), (source, err)
        assert not (tmp_path / "child").exists()
    assert (tmp_path / "existing").exists()


def test_failure_leaves_nothing_behind(ckt, parent, tmp_path, monkeypatch):
    monkeypatch.setattr(git, "run_visibly", lambda *args, **kwargs: False)
    assert ckt("derive", "trees/parent", "child")[0] == 1
    assert not (tmp_path / "child").exists()


def test_derive_from_derived_without_origin(ckt, parent, tmp_path):
    ckt("derive", "trees/parent", "one")
    assert ckt("derive", "one", "two")[0] == 0
    one, two = tmp_path / "one", tmp_path / "two"
    assert remotes(two) == remotes(one)
    assert refs(two, "refs/remotes") == refs(one, "refs/remotes") != ""
    head = git.run("symbolic-ref", "refs/remotes/parent/HEAD", cwd=two)
    assert head == "refs/remotes/parent/master-next"
    git.run("fetch", "parent", cwd=two)
