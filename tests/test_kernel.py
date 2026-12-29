import io

import pytest
import yaml

from git_ckt import git, series


@pytest.fixture
def series_file(tmp_path, monkeypatch):
    """A kernel-series.yaml pointing at local repositories, with an empty CWD."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")

    def repo(name):
        path = tmp_path / "remotes" / name
        path.mkdir(parents=True)
        git.run("init", "--initial-branch=main", cwd=path)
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
                    "packages": {
                        "linux-amd-embedded": {
                            "repo": [repo("amd"), "master-next"],
                            "repo-push": ["git@example.com:amd", "other"],
                        }
                    }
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


def test_snaps_only(clone, tmp_path):
    assert clone("resolute", "linux", "--packages", "snaps")[0] == 0
    snaps = tmp_path / "cwd/resolute/linux/snaps"
    assert cloned(tmp_path / "cwd/resolute") == ["linux/snaps/pc-kernel", "linux/snaps/pi-kernel"]
    assert git.run("branch", "--show-current", cwd=snaps / "pc-kernel") == "master-next"
    assert git.run("branch", "--show-current", cwd=snaps / "pi-kernel") == "main"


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
