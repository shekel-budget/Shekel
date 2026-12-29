"""``deploy_stand_ins.sh``'s two stand-ins, each run by bash as ``deploy_runs`` runs a README
block, in front of a ``docker`` that writes down what reaches it and a throwaway repository.

What they must not do is stand in for more than the unpublished image a block installs and the
repository's files: a command they do not name, another image's pull among them, reaches
``docker`` word for word, and a ``curl`` they do not know, or of another site, fails rather than
passing unrun.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tools.ci import repo_root, scratch

STAND_INS = repo_root.REPO / "tools" / "ci" / "deploy_stand_ins.sh"
#: The image a block installs, the commit it was built from, and another image.
BUILT, REVISION = "shekel:main", "c" * 40
RELEASED = "ghcr.io/shekel-budget/shekel:latest"
#: Where GitHub serves the repository's files from, as the README names it.
RAW = "https://raw.githubusercontent.com/shekel-budget/Shekel"
#: A ``docker`` that prints its arguments, each in brackets.
DOCKER = "#!/bin/sh\nprintf '[%s]' \"$@\"\necho\n"
REVISION_OF = "docker image inspect --format '{{index .Config.Labels \"revision\"}}'"


def _bash(folder: Path, commands: str, checkout: Path | None = None
          ) -> subprocess.CompletedProcess[str]:
    """``commands`` run in ``folder`` behind the stand-ins, as ``deploy_runs`` runs a block."""
    bindir = folder / "bin"
    bindir.mkdir()
    (bindir / "docker").write_text(DOCKER, encoding="utf-8")
    (bindir / "docker").chmod(0o755)
    return subprocess.run(
        ["bash", "-euo", "pipefail", "-c", f'source "{STAND_INS}"\n{commands}'], cwd=folder,
        env={"PATH": f"{bindir}:/usr/bin:/bin", "BUILT": BUILT, "REVISION": REVISION,
             "CHECKOUT": str(checkout or folder)},
        capture_output=True, text=True, check=False)


@pytest.mark.parametrize(("command", "reached"), [
    (f"docker pull {BUILT}", f"[image][inspect][--format][held: {{{{.Id}}}}][{BUILT}]"),
    ("docker compose pull", "[compose][pull][--quiet][--policy][missing]"),
    ("docker compose pull db", "[compose][pull][--quiet][--policy][missing][db]"),
    ("docker compose up -d --wait db", "[compose][up][--pull][missing][-d][--wait][db]"),
    # Every other command, word for word.
    (f"docker pull {RELEASED}", f"[pull][{RELEASED}]"),
    ("docker volume create 'a b'", "[volume][create][a b]"),
    ("docker exec shekel-prod-db /hook.sh", "[exec][shekel-prod-db][/hook.sh]"),
    ("docker compose down -v", "[compose][down][-v]"),
    (f"{REVISION_OF} {RELEASED}",
     f"[image][inspect][--format][{{{{index .Config.Labels \"revision\"}}}}][{RELEASED}]"),
])
def test_docker_is_asked_no_registry_and_otherwise_as_written(tmp_path, command, reached):
    """The image the block installs, which the daemon holds, is asked of no registry; a command
    no stand-in names, another image's pull among them, reaches ``docker`` as the README writes
    it."""
    ran = _bash(tmp_path, command)
    assert (ran.returncode, ran.stdout) == (0, f"{reached}\n"), ran.stderr


def test_the_image_a_block_installs_names_the_commit_it_was_built_from(tmp_path):
    """The README reads the commit off the image's label, which a build in CI does not write:
    asked of the image the block installs, ``docker image inspect`` answers the commit."""
    ran = _bash(tmp_path, f'REV=$({REVISION_OF} {BUILT})\necho "${{REV:?}}"')
    assert (ran.returncode, ran.stdout) == (0, f"{REVISION}\n"), ran.stderr


def test_curl_takes_a_file_at_the_commit_its_address_names(tmp_path):
    """Each of the download block's two forms writes the file the named commit holds, not the
    checkout's newer one: ``-O`` by its own name, ``-o`` where it says."""
    repo = scratch.repository(tmp_path)
    first = scratch.commit_files(repo, scratch.commit(repo, "base"), "first",
                                 {"compose.yml": "first\n", "deploy/start.sh": "start\n"})
    scratch.commit_files(repo, first, "second", {"compose.yml": "second\n"})
    install = tmp_path / "install"
    install.mkdir()
    ran = _bash(install, f'curl -f -O "{RAW}/{first}/compose.yml"\n'
                         f'curl -f -o kept.sh "{RAW}/{first}/deploy/start.sh"', repo)
    assert ran.returncode == 0, ran.stderr
    assert (install / "compose.yml").read_text("utf-8") == "first\n"
    assert (install / "kept.sh").read_text("utf-8") == "start\n"


@pytest.mark.parametrize(("command", "said"), [
    (f"curl -O {RAW}/HEAD/a", "no stand-in for: curl -O"),
    (f"curl -f {RAW}/HEAD/a", "no stand-in for: curl -f"),
    (f"curl -f -L -o a {RAW}/HEAD/a", "no stand-in for: curl -f -L -o a"),
    ("curl -f -O https://example.com/a", "not a file of the repository"),
    (f"curl -f -O {RAW}/HEAD/absent", "absent"),
])
def test_curl_fails_on_what_it_does_not_stand_in_for(tmp_path, command, said):
    """Another form of ``curl``, another site's file and a file the commit lacks each stop the
    block, saying which."""
    repo = scratch.repository(tmp_path)
    scratch.run(repo, "checkout", "--quiet", "--detach", scratch.commit(repo, "empty"))
    ran = _bash(tmp_path, f"{command}\necho went on", repo)
    assert ran.returncode != 0
    assert "went on" not in ran.stdout
    assert said in ran.stderr
