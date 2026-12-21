"""A throwaway repository a test commits to, as a session would push to a source, and a build run
as the test's own account."""

import subprocess
from pathlib import Path

# The tests' own git, which commits as nobody and reads none of the account's settings.
_GIT_ENVIRONMENT = {"PATH": "/usr/bin", "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "test",
                    "GIT_AUTHOR_EMAIL": "test@example.invalid", "GIT_COMMITTER_NAME": "test",
                    "GIT_COMMITTER_EMAIL": "test@example.invalid"}


class Repository:
    """A repository a source names, which the test commits to as a session would push."""

    def __init__(self, path: Path, branch: str) -> None:
        """Make the repository at ``path``, on ``branch``, with one commit."""
        self.path = path
        path.mkdir(parents=True)
        self.git("init", "--quiet", f"--initial-branch={branch}")
        self.commit("first")

    def git(self, *arguments: str) -> str:
        """What git prints for ``arguments`` in the repository; it must succeed."""
        return subprocess.run(["git", "-C", str(self.path), *arguments], check=True,
                              capture_output=True, text=True, env=_GIT_ENVIRONMENT).stdout

    def commit(self, name: str, files: dict[str, str] | None = None) -> str:
        """Commit ``files`` (path to text), or a file called ``name``, on the branch checked out.

        Returns the commit's id.
        """
        for path, text in (files or {name: name}).items():
            (self.path / path).parent.mkdir(parents=True, exist_ok=True)
            (self.path / path).write_text(text, encoding="utf-8")
        self.git("add", "--all")
        self.git("commit", "--quiet", "--message", name)
        return self.git("rev-parse", "HEAD").strip()

    def switch(self, branch: str, create: bool = False) -> None:
        """Check out ``branch``, made from the one checked out when ``create``."""
        self.git("switch", "--quiet", *(["--create"] if create else []), branch)


def directly(command: list[str], environment: dict[str, str]) -> list[str]:
    """The command line that runs a build's ``command``, with ``environment`` alone, as the test.

    The build in place of ``build.systemd_run``, which only root can start.
    """
    return ["/usr/bin/env", "-i", *(f"{key}={value}" for key, value in environment.items()),
            *command]
