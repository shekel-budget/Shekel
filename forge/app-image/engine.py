"""Docker, as the builder of production's image asks it: to load an image, to say what it holds,
and to remove one (measured on Docker 29.10.2, 2026-12-23)."""

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from image_archive import REVISION
from refusal import Refusal

_WHAT = "{{json .Id}} {{json .Config.Labels}}"


@dataclass(frozen=True)
class Docker:
    """The machine's Docker, by the command line that begins each question to it."""

    command: tuple[str, ...] = ("/usr/bin/docker",)

    def load(self, archive: Path) -> None:
        """Load the image in ``archive``.

        Raises Refusal, quoting Docker, when it cannot.
        """
        self._answer("image", "load", "--quiet", "--input", str(archive))

    def commit(self, reference: str, digest: str) -> str | None:
        """The commit that the image ``reference``, an address and ``digest``, says it was built
        from: None when it says none.

        Raises Refusal when Docker holds no such image, or answers with one of another digest.
        """
        answer = self._answer("image", "inspect", "--format", _WHAT, reference)
        held, _, labels = answer.partition(" ")
        if json.loads(held) != digest:
            raise Refusal(f"docker answers for {reference} with {held}")
        return (json.loads(labels) or {}).get(REVISION)

    def holds(self, name: str) -> bool:
        """Whether Docker holds an image called ``name``.

        Raises Refusal when Docker does not answer, so that a Docker that is down never reads as
        an image that is gone.
        """
        return bool(self._answer("image", "ls", "--quiet", name).strip())

    def remove(self, name: str) -> str | None:
        """Remove the image called ``name``, which Docker holds: None once it is removed, and
        otherwise why it is not, as when a container uses it, running or stopped."""
        ran = self._run("image", "rm", name)
        return None if ran.returncode == 0 else ran.stderr.strip()

    def _answer(self, *arguments: str) -> str:
        """What Docker prints for ``arguments``.

        Raises Refusal, quoting it, when it fails.
        """
        ran = self._run(*arguments)
        if ran.returncode != 0:
            raise Refusal(f"docker {' '.join(arguments)}, exit {ran.returncode}: "
                          f"{ran.stderr.strip()}")
        return ran.stdout

    def _run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        """Docker asked ``arguments``, whatever its exit."""
        return subprocess.run([*self.command, *arguments], check=False, capture_output=True,
                              text=True, encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL)
