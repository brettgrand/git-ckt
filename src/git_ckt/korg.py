"""The list of repositories on git.kernel.org."""

import gzip
import json
import urllib.request

from git_ckt import output
from git_ckt.errors import CktError

MANIFEST_URL = "https://git.kernel.org/manifest.js.gz"
_ROOT = "/pub/scm/"


def load_fork_groups() -> dict[str, str]:
    """Map the paths of repositories below pub/scm to the ID of their fork group.

    Repositories in the same group have common history. Those without related
    repositories are left out.
    """
    output.verbose(f"Reading {MANIFEST_URL}.")
    try:
        with urllib.request.urlopen(MANIFEST_URL, timeout=30) as response:
            manifest = json.loads(gzip.decompress(response.read()))
        return {
            name.removeprefix(_ROOT): entry["forkgroup"]
            for path, entry in manifest.items()
            if entry.get("forkgroup")
            for name in (path, *entry.get("symlinks", ()))
        }
    except (OSError, EOFError, ValueError, AttributeError) as e:
        raise CktError(f"cannot read {MANIFEST_URL}: {e}") from e
