"""The forge's programs and approved set as its package lays them out.

The package ``homelab-forge`` installs them so under ``/usr/lib/homelab-forge``
(``packages/homelab-forge``, whose test holds the package to this layout), and the tests of the
programs run them laid out so (``_installed.py``), so what those tests pass is what the package
installs.
"""
from __future__ import annotations

import pathlib
import shutil
import stat

ROOT = pathlib.Path(__file__).resolve().parents[2]
GITEA = ROOT / "forge/gitea"
#: The state folder, as ``common.sh`` and the live forge's compose file each name it.
STATE = "/var/lib/homelab-forge"
#: The compose files of a set.
COMPOSE = ("docker-compose.yml", "docker-compose.live.yml", "docker-compose.throwaway.yml")
#: What stands in for gitleaks's pinned build, which the package's build is given.
PINNED_BUILD = "the pinned build\n"


def held(folder: pathlib.Path) -> dict[str, tuple[int, bytes | None]]:
    """Each path in ``folder``, and ``folder`` itself, to its mode and, for a file, its content."""
    return {str(path.relative_to(folder)): (stat.S_IMODE(path.stat().st_mode),
                                            path.read_bytes() if path.is_file() else None)
            for path in (folder, *folder.rglob("*"))}


def lay_out(folder: pathlib.Path) -> None:
    """Lay the programs, and the approved set beside them, out in ``folder``, which is made."""
    folder.mkdir(parents=True)
    for program in (GITEA / "programs").glob("*.sh"):
        shutil.copy2(program, folder)
    approved = folder / "set"
    approved.mkdir()
    for file in COMPOSE:
        shutil.copy2(GITEA / file, approved)
    for part in ("config", "secret-check"):
        shutil.copytree(GITEA / part, approved / part)
    gitleaks = approved / "secret-check/gitleaks"
    gitleaks.write_text(PINNED_BUILD, encoding="utf-8")
    gitleaks.chmod(0o755)
