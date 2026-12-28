"""Controls for the image build of a CI machine that has no runner (step#4380):
``forge/ci-runner/app-image.sh``, which the machine's boot runs, and what the host tells the boot.

The script is RUN here on a real ``git archive``, with the repository's own recipe,
``scripts/build_app_image.sh``, and stand-ins for ``docker`` and for ``shekel-as-runner``, the
machine's way to the runner's account.  What a machine itself does with it (its drives, its
Docker, its power-off) no test here sees: ``forge/ci-runner/README.md``, "Building the app
image", says how that was measured.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tools.ci import repo_root, scratch

#: The machine's folder of the repository, and the files of it read or run here.
MACHINE = repo_root.REPO / "forge" / "ci-runner"
SCRIPT = MACHINE / "app-image.sh"
#: The recipe and the tax-law check, which the script runs from the source it is handed.
RECIPE = "scripts/build_app_image.sh"
TAX_LAW = "scripts/check_tax_law.py"
IMAGE = "shekel.localhost/shekel:test"
BUILDER = "urn:shekel:test"
DIGEST = "sha256:" + "0123456789abcdef" * 4
#: What the stand-in ``docker save`` prints.
ARCHIVE = b"the image, as docker save writes it"

#: A stand-in ``docker``: it adds its arguments to ``LOG``, a JSON line each time, with the mode
#: of each file of the tree a build is handed.  It writes a build's metadata, prints
#: :data:`ARCHIVE` for ``save``, and fails, before doing either, at the command ``FAILS`` names.
DOCKER = f"""#!{sys.executable}
import json, os, pathlib, sys
args = sys.argv[1:]
modes = {{}}
if args[0] == "buildx":
    tree = pathlib.Path(args[-1])
    modes = {{str(path.relative_to(tree)): oct(path.stat().st_mode & 0o777)
             for path in [tree, *tree.rglob("*")]}}
with open(os.environ["LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({{"args": args, "modes": modes,
                          "progress": os.environ.get("BUILDKIT_PROGRESS")}}) + "\\n")
if args[0] == os.environ.get("FAILS"):
    sys.exit(7)
if args[0] == "buildx":
    with open(args[args.index("--metadata-file") + 1], "w", encoding="utf-8") as metadata:
        json.dump({{"containerimage.digest": "{DIGEST}"}}, metadata)
if args[0] == "save":
    sys.stdout.buffer.write({ARCHIVE!r})
"""


@pytest.fixture(name="source")
def _source(tmp_path: Path) -> tuple[Path, str]:
    """What ``git archive`` writes of a small commit holding the repository's own recipe and
    tax-law check, and that commit."""
    repo = scratch.repository(tmp_path, "repo")
    (repo / "scripts").mkdir()
    for name in (RECIPE, TAX_LAW):
        shutil.copy2(repo_root.REPO / name, repo / name)
    (repo / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    scratch.run(repo, "add", "--all")
    scratch.run(repo, "commit", "--quiet", "--message", "source")
    archive = tmp_path / "source.tar"
    scratch.run(repo, "archive", "--output", str(archive), "HEAD")
    return archive, scratch.run(repo, "rev-parse", "HEAD")


def _build(folder: Path, source: Path, **env: str
           ) -> tuple[subprocess.CompletedProcess, list[dict], bytes]:
    """RUN the script on ``source``: its result, what ``docker`` was asked, each time, and what
    the archive's drive then holds.  The drive is a blank file, as the host makes it."""
    for name in ("bin", "temp"):
        (folder / name).mkdir()
    for name, text in (("docker", DOCKER), ("shekel-as-runner", '#!/bin/bash\nexec "$@"\n')):
        (folder / "bin" / name).write_text(text, encoding="utf-8")
        (folder / "bin" / name).chmod(0o755)
    drive, log = folder / "image.tar", folder / "docker.log"
    drive.touch()
    log.touch()
    result = subprocess.run(
        [SCRIPT, source, drive, IMAGE, BUILDER], check=False, capture_output=True, text=True,
        timeout=30, env={"PATH": f"{folder / 'bin'}:/usr/bin:/bin", "LOG": str(log),
                         "TMPDIR": str(folder / "temp"), **env})
    asked = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert not list((folder / "temp").iterdir()), "it left its copy of the source"
    return result, asked, drive.read_bytes()


class TestTheBuild:
    """``app-image.sh``, RUN."""

    def test_it_builds_the_archive_s_commit_judges_its_tax_law_and_hands_it_over(
            self, tmp_path, source):
        """Three calls, in this order.  The build is the source's own recipe: the image's name
        and builder as the host gave them, the revision label the commit the archive itself
        names, and plain progress lines, since a machine's console is a terminal.  The tax-law
        check is the source's, run in the image just built, with no network.  The archive's
        drive then holds what ``docker save`` wrote."""
        archive, commit = source
        result, asked, drive = _build(tmp_path, archive)
        assert result.returncode == 0, result.stderr
        build, law, save = asked
        tree = build["args"][-1]
        build["args"][build["args"].index("--metadata-file") + 1] = "METADATA"
        assert build["args"] == [
            "buildx", "build", "--label", f"org.opencontainers.image.revision={commit}",
            "--attest", f"type=provenance,mode=max,builder-id={BUILDER}", "--tag", IMAGE,
            "--load", "--metadata-file", "METADATA", tree]
        assert build["progress"] == "plain"
        assert law["args"] == [
            "run", "--rm", "--network", "none", "--entrypoint", "python", "--mount",
            f"type=bind,source={tree}/{TAX_LAW},target=/home/shekel/app/{TAX_LAW},readonly",
            IMAGE, TAX_LAW, "refuse"]
        assert save["args"] == ["save", IMAGE]
        assert drive == ARCHIVE
        assert f"built {IMAGE}@{DIGEST}" in result.stdout

    def test_the_tree_it_builds_has_a_checkout_s_modes(self, tmp_path, source):
        """``git archive`` writes 0664 and 0775, and the Dockerfile's COPY keeps what it finds:
        the tree is built as 0644 and 0755, so the image's files are the ones CI checked."""
        archive, _ = source
        listed = subprocess.run(["tar", "-tvf", archive], check=True, capture_output=True,
                                text=True).stdout
        assert "-rw-rw-r--" in listed, "git archive no longer writes what this guards against"
        _, asked, _ = _build(tmp_path, archive)
        assert asked[0]["modes"] == {".": "0o755", "Dockerfile": "0o644", "scripts": "0o755",
                                     RECIPE: "0o755", TAX_LAW: "0o644"}

    @pytest.mark.parametrize(("fails", "calls"), [("buildx", 1), ("run", 2), ("save", 3)])
    def test_a_step_that_fails_fails_it_and_leaves_the_drive_blank(
            self, tmp_path, source, fails, calls):
        """A build that fails, a tax-law check that refuses and a save that writes nothing each
        end it there with docker's own status, so the boot says so, and the host finds no
        archive."""
        result, asked, drive = _build(tmp_path, source[0], FAILS=fails)
        assert (result.returncode, len(asked), drive) == (7, calls, b"")

    def test_a_source_that_names_no_commit_is_refused(self, tmp_path):
        """A tar archive ``git archive`` did not write names no commit, and an image that says
        no commit is one the deploy refuses (ruling#5433): docker is asked for nothing."""
        plain = tmp_path / "plain.tar"
        subprocess.run(["tar", "-cf", plain, "-C", repo_root.REPO, "Dockerfile"], check=True)
        result, asked, drive = _build(tmp_path, plain)
        assert (result.returncode, asked, drive) == (1, [], b"")
        assert "names its commit" in result.stderr


class TestWhatTheScriptsAgreeOn:
    """Names two files spell, each on its own side of a machine or an image."""

    def test_the_boot_reads_every_argument_the_host_writes_and_no_other(self):
        """The host names a machine's drives and settings on the kernel command line
        (``slot.sh``, ``network.sh``), and the boot reads them there (``init.sh``).  Were one
        side renamed alone, a machine asked for an image would open a shell and wait."""
        def said(name: str, pattern: str) -> set[str]:
            code = "\n".join(line for line in (MACHINE / name).read_text("utf-8").splitlines()
                             if not line.lstrip().startswith("#"))
            return set(re.findall(pattern, code))

        written = (said("slot.sh", r"(?m)[ \"](shekel\.[a-z_]+)(?:=|$)")
                   | said("network.sh", r"\"(shekel\.[a-z_]+)="))
        read = said("init.sh", r"(shekel\.[a-z_]+)=\*\)")
        assert written == read == {
            "shekel.runner", "shekel.source", "shekel.archive", "shekel.image",
            "shekel.builder", "shekel.inputs", "shekel.plan_door"}

    def test_the_check_is_mounted_where_the_image_keeps_the_app(self):
        """The check finds the ``app`` package beside its own folder, so it is mounted in the
        image's working folder, the Dockerfile's last WORKDIR."""
        folders = re.findall(r"(?m)^WORKDIR (\S+)$",
                             (repo_root.REPO / "Dockerfile").read_text(encoding="utf-8"))
        assert f"readonly APP={folders[-1]}\n" in SCRIPT.read_text(encoding="utf-8")
