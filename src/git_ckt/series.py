"""The Ubuntu kernel source of truth, kernel-series.yaml."""

import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from git_ckt import output
from git_ckt.errors import CktError, SeriesNotFoundError

KERNEL_SERIES_URL = "https://kernel.ubuntu.com/info/kernel-series.yaml"

# The main kernel tree is the one package in a source without a "type" field.
MAIN_TYPE = "linux"

# Snaps are listed apart from the packages and have no type of their own.
SNAP_TYPE = "snaps"

# The file is large and the C loader is many times faster, but it is optional in PyYAML.
_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


@dataclass(frozen=True)
class Repository:
    url: str
    branch: str | None = None


@dataclass(frozen=True)
class Package:
    name: str
    type: str
    repo: Repository | None
    repo_push: Repository | None

    @property
    def directory(self) -> str:
        """Where the package belongs, relative to its source."""
        # A source has at most one package of each type, but can have several snaps.
        return f"{SNAP_TYPE}/{self.name}" if self.type == SNAP_TYPE else self.type


@dataclass(frozen=True)
class Source:
    name: str
    packages: list[Package]
    """Source packages, followed by snaps."""
    parents: list[tuple[str, str]]
    """The (series, source) names this is derived from."""


@dataclass(frozen=True)
class Series:
    name: str
    codename: str
    sources: dict[str, Source]

    def find_source(self, name: str) -> Source:
        """Look up a source by name, with or without its leading "linux-"."""
        source = self.sources.get(name) or self.sources.get(f"linux-{name}")
        if source is None:
            raise CktError(f'cannot find kernel "{name}" in {self.codename}')
        return source

    def ancestors(self, source: Source) -> list[Source]:
        """Return the sources in this series that a source derives from, nearest first."""
        found = {source.name: source}
        queue = [source]
        while queue:
            for series_name, name in queue.pop(0).parents:
                if series_name == self.name and name in self.sources and name not in found:
                    found[name] = self.sources[name]
                    queue.append(found[name])
        return list(found.values())[1:]


def load_series(name: str, path: Path | None = None) -> Series:
    """Load a series by version ("26.04") or codename ("resolute").

    Reads the published kernel-series.yaml unless given the path of a local copy.
    """
    location = str(path) if path else KERNEL_SERIES_URL
    output.verbose(f"Reading {location}.")
    try:
        if path:
            content = path.read_bytes()
        else:
            with urllib.request.urlopen(KERNEL_SERIES_URL, timeout=30) as response:
                content = response.read()
    except OSError as e:
        raise CktError(f"cannot read {location}: {e}") from e
    try:
        data = yaml.load(content, Loader=_Loader)
    except yaml.YAMLError as e:
        raise CktError(f"cannot parse {location}: {e}") from e
    if not isinstance(data, dict):
        raise CktError(f"cannot parse {location}: not a kernel series file")

    for version, record in data.items():
        # The top-level "defaults" record is not a series and has no codename.
        codename = record.get("codename") if isinstance(record, dict) else None
        if codename and name in (version, codename):
            sources = record.get("sources") or {}
            return Series(version, codename, {k: _source(k, v or {}) for k, v in sources.items()})
    raise SeriesNotFoundError(f'cannot find series "{name}" in {location}')


def _source(name: str, record: dict[str, Any]) -> Source:
    packages = [
        _package(package_name, (fields or {}).get("type", MAIN_TYPE), fields or {})
        for package_name, fields in (record.get("packages") or {}).items()
    ]
    snaps = [
        _package(snap_name, SNAP_TYPE, fields or {})
        for snap_name, fields in (record.get("snaps") or {}).items()
    ]
    # Normally a single [series, source] pair, but a few sources have a list of them.
    derived_from = record.get("derived-from") or []
    if derived_from and isinstance(derived_from[0], str):
        derived_from = [derived_from]
    return Source(name, packages + snaps, [(p[0], p[1]) for p in derived_from])


def _package(name: str, package_type: str, fields: dict[str, Any]) -> Package:
    return Package(
        name,
        package_type,
        _repository(fields.get("repo")),
        _repository(fields.get("repo-push")),
    )


def _repository(record: list[str] | None) -> Repository | None:
    return Repository(*record[:2]) if record else None
