import pytest

from git_ckt import cli, git, output
from git_ckt.errors import GitError
from git_ckt.output import Verbosity


@pytest.fixture
def ckt(monkeypatch, capsys):
    """Run git-ckt in-process and return (exit code, stdout, stderr)."""

    def invoke(*args):
        monkeypatch.setattr("sys.argv", ["git-ckt", *args])
        with pytest.raises(SystemExit) as exc:
            cli.main()
        captured = capsys.readouterr()
        return exc.value.code or 0, captured.out, captured.err

    yield invoke
    output.set_verbosity(Verbosity.BRIEF)


def test_version(ckt):
    code, out, _ = ckt("version")
    assert code == 0
    assert out.strip() == cli.package_version("git-ckt")


def test_help_lists_commands(ckt):
    code, out, _ = ckt("help")
    assert code == 0
    assert "git ckt" in out
    assert "version" in out


def test_help_for_command(ckt):
    code, out, _ = ckt("help", "version")
    assert code == 0
    assert "git ckt version" in out


def test_unknown_command(ckt):
    assert ckt("bogus")[0] == 2


def test_conflicting_verbosity(ckt):
    assert ckt("--quiet", "--verbose", "version")[0] == 2


def test_ckt_error_is_reported_without_traceback(ckt, monkeypatch):
    def fail(_):
        raise GitError(("frob",), 128, "fatal: nope\n")

    monkeypatch.setattr(cli, "package_version", fail)
    code, out, err = ckt("--quiet", "version")
    assert (code, out) == (1, "")
    assert err == 'error: cannot run "git frob" (exit status 128)\nfatal: nope\n'


def test_git_run(tmp_path):
    git.run("init", cwd=tmp_path)
    assert git.run("rev-parse", "--is-inside-work-tree", cwd=tmp_path) == "true"
    with pytest.raises(GitError):
        git.run("rev-parse", "--verify", "missing", cwd=tmp_path)


def test_git_command_shown_at_debug(capsys):
    output.set_verbosity(Verbosity.DEBUG)
    try:
        git.run("--version")
    finally:
        output.set_verbosity(Verbosity.BRIEF)
    assert "debug: git --version" in capsys.readouterr().err
