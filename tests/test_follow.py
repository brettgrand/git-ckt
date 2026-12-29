import io

import pytest
import yaml

from git_ckt import git


@pytest.fixture
def identity(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "t")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@example.com")


def commit(path, name, content="x\n"):
    (path / name).write_text(content)
    git.run("add", name, cwd=path)
    git.run("commit", "-m", name, cwd=path)
    return git.run("rev-parse", "HEAD", cwd=path)


def subjects(path):
    return git.run("log", "--format=%s", cwd=path).splitlines()


@pytest.fixture
def remote(identity, tmp_path):
    path = tmp_path / "remote"
    git.run("init", "--initial-branch=master-next", str(path))
    commit(path, "base")
    commit(path, "old")
    return path


@pytest.fixture
def pull(ckt, tmp_path, monkeypatch):
    """Run kernel pull on the derived kernel, with the given answers typed in a terminal."""

    def invoke(*args, answers=None, name="new"):
        stdin = io.StringIO(answers or "")
        stdin.isatty = lambda: answers is not None
        monkeypatch.setattr("sys.stdin", stdin)
        names = (name,) if name else ()
        return ckt("kernel", "pull", "resolute", *names, *args, "--series-file", "../series.yaml")

    return invoke


@pytest.fixture
def new(ckt, remote, tmp_path, monkeypatch):
    """A derived kernel with a commit of its own, whose parent has a new commit."""
    packages = {"linux": {"repo": [str(remote), "master-next"]}}
    series = {"26.04": {"codename": "resolute", "sources": {"linux": {"packages": packages}}}}
    (tmp_path / "series.yaml").write_text(yaml.safe_dump(series))
    (tmp_path / "cwd").mkdir()
    monkeypatch.chdir(tmp_path / "cwd")
    options = ("--series-file", "../series.yaml")
    assert ckt("kernel", "clone", "resolute", "linux", *options)[0] == 0
    assert ckt("kernel", "derive", "resolute", "linux", "new", *options)[0] == 0
    path = tmp_path / "cwd/resolute/linux-new/linux"
    commit(path, "mine")
    commit(remote, "parent-work")
    return path


@pytest.mark.parametrize("answers", ["\n", "r\n", "Rebase\n", "what\nrebase\n"])
def test_rebase_is_the_default(pull, new, answers):
    code, _, err = pull(answers=answers)
    assert code == 0
    assert "parent/master-next has 1 new commits. resolute/linux-new/linux has 1 of its own." in err
    assert "Rebase, merge or skip? [rebase]" in err
    assert "Pulled 1 of 1 repositories." in err
    assert subjects(new) == ["mine", "parent-work", "old", "base"]


def test_merge(pull, new):
    assert pull(answers="m\n")[0] == 0
    assert git.run("rev-list", "--count", "--merges", "HEAD", cwd=new) == "1"
    assert (new / "parent-work").exists()


def test_skip(pull, new):
    code, _, err = pull(answers="skip\n")
    assert code == 0
    assert "Pulled 0 of 1 repositories. Skipped 1." in err
    assert subjects(new) == ["mine", "old", "base"]


def test_nothing_changes_without_an_answer(pull, new):
    code, _, err = pull()
    assert code == 0
    assert "use --derived" in err
    assert subjects(new) == ["mine", "old", "base"]
    # End of input, as with Ctrl-D.
    assert pull(answers="")[0] != 0
    assert subjects(new) == ["mine", "old", "base"]


def test_answer_in_advance(pull, new):
    assert pull("--derived", "skip")[0] == 0
    assert subjects(new) == ["mine", "old", "base"]
    code, _, err = pull("--derived", "rebase")
    assert code == 0
    assert "skip?" not in err
    assert subjects(new) == ["mine", "parent-work", "old", "base"]


def test_does_not_ask_if_up_to_date(pull, new):
    pull("--derived", "rebase")
    code, _, err = pull(answers="")
    assert code == 0
    assert "Already up to date with parent/master-next." in err


def test_updates_clones_and_derived(pull, new, remote):
    code, _, err = pull(answers="\n", name=None)
    assert code == 0
    assert "Pulled 2 of 2 repositories." in err
    assert subjects(new.parent.parent / "linux/linux") == subjects(remote)


def test_rebased_parent(pull, new, remote):
    # Replace "old" by a different commit, which conflicts if "old" is applied again.
    git.run("reset", "--hard", "HEAD~2", cwd=remote)
    commit(remote, "old", "rewritten\n")
    code, _, err = pull(answers="\n")
    assert code == 0
    assert "has 1 of its own" in err
    assert subjects(new) == ["mine", "old", "base"]
    assert (new / "old").read_text() == "rewritten\n"


@pytest.mark.parametrize("action", ["rebase", "merge"])
def test_conflict_is_left_to_the_user(pull, new, remote, action):
    commit(remote, "mine", "theirs\n")
    code, _, err = pull("--derived", action)
    assert code == 1
    assert f'"git {action} --continue"' in err
    assert git.operation_in_progress(new) == action
    code, _, err = pull("--derived", action)
    assert code == 1
    assert f"has a {action} in progress" in err
    git.run(action, "--abort", cwd=new)
    assert subjects(new) == ["mine", "old", "base"]


def test_local_changes_are_kept(pull, new):
    (new / "base").write_text("changed\n")
    code, _, err = pull("--derived", "rebase")
    assert code == 1
    assert "--continue" not in err
    assert (new / "base").read_text() == "changed\n"
    assert subjects(new) == ["mine", "old", "base"]


@pytest.fixture
def project(new, tmp_path):
    """The repository of the derived kernel, and another clone of it."""
    git.run("init", "--bare", "--initial-branch=master-next", str(tmp_path / "project"))
    git.run("remote", "add", "origin", str(tmp_path / "project"), cwd=new)
    git.run("push", "-u", "origin", "master-next", cwd=new)
    git.run("clone", str(tmp_path / "project"), str(tmp_path / "colleague"))
    return tmp_path / "colleague"


def test_pulls_from_own_repository_first(pull, new, project):
    commit(project, "theirs")
    git.run("push", cwd=project)
    code, _, err = pull(answers="\n")
    assert code == 0
    assert "needs a forced push" in err
    assert subjects(new) == ["theirs", "mine", "parent-work", "old", "base"]


def test_diverged_from_own_repository(pull, new, project):
    commit(project, "theirs")
    git.run("push", cwd=project)
    commit(new, "more")
    code, _, err = pull("--derived", "rebase")
    assert code == 1
    assert "cannot pull resolute/linux-new/linux" in err
    assert subjects(new) == ["more", "mine", "old", "base"]


def test_branch_that_the_parent_lacks(pull, new):
    git.run("switch", "-c", "topic", cwd=new)
    code, _, err = pull("--derived", "rebase")
    assert code == 0
    assert "is on topic, which its parent does not have, skipping" in err
