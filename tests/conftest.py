import pytest

from git_ckt import cli, output
from git_ckt.output import Verbosity


@pytest.fixture
def ckt(monkeypatch, capfd):
    """Run git-ckt in-process and return (exit code, stdout, stderr)."""

    def invoke(*args):
        monkeypatch.setattr("sys.argv", ["git-ckt", *args])
        with pytest.raises(SystemExit) as exc:
            cli.main()
        captured = capfd.readouterr()
        return exc.value.code or 0, captured.out, captured.err

    yield invoke
    output.set_verbosity(Verbosity.BRIEF)
