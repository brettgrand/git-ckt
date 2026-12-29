"""Exceptions reported to the user without a traceback."""


class CktError(Exception):
    """An expected failure. Phrase the message as "cannot ..."."""

    exit_code = 1


class SeriesNotFoundError(CktError):
    """A name matches no series in kernel-series.yaml."""


class GitError(CktError):
    """A git command exited with a non-zero status."""

    def __init__(self, args: tuple[str, ...], returncode: int, stderr: str) -> None:
        self.git_args = args
        self.returncode = returncode
        self.stderr = stderr.strip()
        message = f'cannot run "git {" ".join(args)}" (exit status {returncode})'
        if self.stderr:
            message += f"\n{self.stderr}"
        super().__init__(message)
