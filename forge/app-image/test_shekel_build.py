"""The build of production's image from ``main`` (``shekel_build.py``), whole: a throwaway
repository in Gitea's place, and stand-ins for the sealed machine and Docker (``stand_ins.py``).

None of these sees a real machine, Docker or unit: step#4380's proof on this project's computer
does (task#6100).  The read of the folder as Gitea's account, and that no address with a port can
stand in for it, are ``forge/host/test_fetch.py``'s.
"""

import dataclasses
import subprocess
from pathlib import Path
from typing import Any

import pytest

from builds import ARCHIVE, Record, image_name
from refusal import Refusal
from shekel_build import GITEA, MAIN, Host, build, main
from sources import REACHABLE, Branch, Source
from stand_ins import FakeDocker, FakeMachine, Image, fake_machine, saved
from throwaway import Repository

STAMP = "20261223T170000Z"
NAME = image_name(STAMP)


@pytest.fixture(name="shekel")
def _shekel(tmp_path: Path) -> Repository:
    """Shekel's repository in Gitea's folder, with one commit on ``main``."""
    return Repository(tmp_path / "gitea" / "shekel.git", MAIN)


@pytest.fixture(name="machine")
def _machine(tmp_path: Path) -> FakeMachine:
    """A sealed machine that builds what it is asked."""
    return fake_machine(tmp_path / "machine")


@pytest.fixture(name="host")
def _host(tmp_path: Path, shekel: Repository, machine: FakeMachine, record: Record) -> Host:
    """Where the tests build: read as the test's own account, since only root may become
    Gitea's."""
    work = tmp_path / "work"
    work.mkdir()
    source = Source(GITEA.name, str(shekel.path), (Branch(MAIN, REACHABLE, ()),))
    return Host(source, tmp_path / "mirrors", work, "6", record, machine.commands)


def _nothing_is_left(host: Host, docker: FakeDocker) -> None:
    """Check that a failed build left the record, and Docker, as they were: empty."""
    assert not list(host.record.folder.iterdir())
    assert docker.images() == {}


def test_main_is_built_loaded_and_recorded(
        host: Host, shekel: Repository, machine: FakeMachine, docker: FakeDocker) -> None:
    """``main``'s newest commit goes to a machine on the build's slot, and what the machine made of
    it is Docker's and in the record: by one name, with that commit, and with the archive Docker
    loaded."""
    commit = shekel.commit("released", {"Dockerfile": "FROM scratch\n"})
    folder = build(host, STAMP)
    source = host.work / "source.tar"
    assert machine.asked() == [
        ["prepare", "6"],
        ["source", "6", str(source), NAME, "urn:shekel:shekel-build"],
        ["boot", "6"]]
    listed = subprocess.run(["tar", "-tf", str(source)], check=True, capture_output=True,
                            text=True).stdout.split()
    assert listed == ["Dockerfile", "first"]
    digest, labels = docker.images()[NAME]
    assert labels == {"org.opencontainers.image.revision": commit}
    assert folder == host.record.folder / STAMP
    assert (folder / "commit").read_text(encoding="utf-8") == f"{commit}\n"
    assert (folder / "reference").read_text(encoding="utf-8") == f"shekel.invalid/app@{digest}\n"
    assert (folder / ARCHIVE).is_file()
    assert host.record.kept() == [STAMP]


def test_nothing_but_main_s_own_branch_changes_what_is_built(
        host: Host, shekel: Repository) -> None:
    """A side branch, a pull request's ref and a tag named ``main``, each at a newer commit, leave
    the build at the commit ``main``'s branch is at."""
    landed = shekel.commit("landed")
    shekel.switch("side", create=True)
    newer = shekel.commit("not landed")
    shekel.git("update-ref", "refs/pull/7/head", newer)
    shekel.git("tag", MAIN, newer)
    shekel.git("update-ref", "refs/heads/refs/heads/main", newer)
    folder = build(host, STAMP)
    assert (folder / "commit").read_text(encoding="utf-8") == f"{landed}\n"


def test_a_main_that_moved_backwards_is_not_built(
        host: Host, shekel: Repository, machine: FakeMachine) -> None:
    """Root's mirror remembers the ``main`` of the last build, so an older or other history put in
    its place is refused before a machine is made."""
    first = shekel.git("rev-parse", "HEAD").strip()
    shekel.commit("released")
    build(host, STAMP)
    shekel.git("reset", "--quiet", "--hard", first)
    made = machine.asked()
    with pytest.raises(Refusal, match="(?s)branch main cannot be fetched .*non-fast-forward"):
        build(host, "20261223T180000Z")
    assert machine.asked() == made
    assert host.record.kept() == [STAMP]


def test_a_folder_that_is_gone_stops_the_build(host: Host, machine: FakeMachine) -> None:
    """There is no other place ``main`` is read from: while Gitea's folder is not there, nothing is
    built, whatever answers for Gitea elsewhere."""
    with pytest.raises(Refusal, match="branch main cannot be fetched"):
        build(dataclasses.replace(host, source=dataclasses.replace(
            host.source, url=f"{host.source.url}.gone")), STAMP)
    assert machine.asked() == []


def test_another_commit_s_image_is_refused(
        host: Host, machine: FakeMachine, docker: FakeDocker) -> None:
    """A machine that leaves an image of the right name, built from another commit, has nothing
    loaded and nothing recorded."""
    (machine.state / "left").write_bytes(saved(Image(NAME, "f" * 40).files))
    with pytest.raises(Refusal, match="was built from 'ffffffff.*', not "):
        build(host, STAMP)
    _nothing_is_left(host, docker)


def test_a_second_image_is_refused(
        host: Host, shekel: Repository, machine: FakeMachine, docker: FakeDocker) -> None:
    """A machine that leaves another image beside the one asked for has neither loaded."""
    def second(named: dict[str, Any]) -> None:
        """Have the archive name its image twice, by another name."""
        named["manifests"].append(named["manifests"][0] | {"annotations": {
            "io.containerd.image.name": "shekel.invalid/app:other"}})

    commit = shekel.git("rev-parse", "HEAD").strip()
    (machine.state / "left").write_bytes(saved(Image(NAME, commit, named=second).files))
    with pytest.raises(Refusal, match="names 2 images, not the one"):
        build(host, STAMP)
    _nothing_is_left(host, docker)


def test_a_build_that_fails_in_its_machine_says_why(
        host: Host, machine: FakeMachine, docker: FakeDocker,
        capsys: pytest.CaptureFixture[str]) -> None:
    """The machine powers off as it does when it built, its drive blank: the program fails, and
    shows the end of the console, each character a terminal acts on escaped, and where the rest
    is."""
    (machine.state / "left").write_bytes(bytes(4096))
    assert main(host) == 1
    said = capsys.readouterr().err
    assert said.startswith("shekel-build: nothing was built: the machine's drive is blank: it "
                           "wrote no image\nThe machine's console ends:\nshekel-init: the "
                           "machine's console\n\\x1b[31ma colour\\x1b[0m\nThe whole of it: ")
    assert "--namespace=shekel-ci" in said.splitlines()[-1]
    _nothing_is_left(host, docker)


@pytest.mark.parametrize(("exits", "why"), [
    ("prepare 1", "shekel-ci-slot prepare 6, exit 1: the slots' script cannot prepare"),
    ("source 1", "shekel-ci-slot source 6 .*, exit 1: the slots' script cannot source"),
    ("boot 148", "the machine could not be run, exit 148\nThe machine's console ends:\n"),
])
def test_a_machine_that_cannot_be_made_or_run_stops_the_build(
        host: Host, machine: FakeMachine, docker: FakeDocker, exits: str, why: str) -> None:
    """Each of the slots' steps that fails ends the build there, saying which and why, though the
    drive may hold an image."""
    (machine.state / "exits").write_text(exits, encoding="utf-8")
    with pytest.raises(Refusal, match=why):
        build(host, STAMP)
    assert machine.asked()[-1][0] == exits.split()[0]
    _nothing_is_left(host, docker)


@pytest.mark.parametrize("gone", ["the record's folder", "the slots' script"])
def test_what_this_host_lacks_is_said_as_any_other_failure_is(
        host: Host, tmp_path: Path, docker: FakeDocker, capsys: pytest.CaptureFixture[str],
        gone: str) -> None:
    """An error of this host's own, as a full disk is, says that nothing was built and why, not
    where in the program it happened."""
    nowhere = tmp_path / "nowhere"
    lacking = {
        "the record's folder": {"record": dataclasses.replace(host.record, folder=nowhere)},
        "the slots' script": {"commands": dataclasses.replace(host.commands,
                                                              slot=(str(nowhere),))}}[gone]
    assert main(dataclasses.replace(host, **lacking)) == 1
    said = capsys.readouterr().err
    assert said.startswith("shekel-build: nothing was built: [Errno 2] No such file or directory")
    assert str(nowhere) in said and "Traceback" not in said
    _nothing_is_left(host, docker)


def test_an_image_docker_reads_as_another_commit_s_is_not_recorded(
        host: Host, docker: FakeDocker) -> None:
    """What a deploy runs is what Docker holds, so its own answer decides: an image it reads
    otherwise than root did goes out of it, unrecorded."""
    docker.tell("reads", "f" * 40)
    with pytest.raises(Refusal, match="docker reads the archive root wrote as an image of 'ffff"):
        build(host, STAMP)
    _nothing_is_left(host, docker)


def test_a_build_clears_what_one_cut_short_left(
        host: Host, docker: FakeDocker, capsys: pytest.CaptureFixture[str]) -> None:
    """A build ended by its time limit or a power cut left its folder and image: the next one takes
    both away, and its own is all there is."""
    (host.record.begin("20261222T170000Z") / ARCHIVE).write_bytes(b"part of an archive")
    docker.hold(image_name("20261222T170000Z"))
    assert main(host) == 0
    stamp, = host.record.kept()
    assert [path.name for path in host.record.folder.iterdir()] == [stamp]
    assert list(docker.images()) == [image_name(stamp)]
    reference = (host.record.folder / stamp / "reference").read_text(encoding="utf-8").strip()
    assert capsys.readouterr().out.splitlines()[-1] == (
        f"built {reference}, kept in {host.record.folder / stamp}")
