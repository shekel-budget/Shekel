"""The filler, over a small commit whose every input a stand-in for the publishers serves
(``stand_in.py``).
"""

import json
import os
import random
import shutil
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from filler import Branches, Filler, Wanted
from pins import Pin
from stand_in import (
    DEBIAN,
    ELSEWHERE,
    INPUTS,
    OCI,
    PYTHON,
    RELEASE,
    TOOL,
    WHEEL,
    WHEEL_PAGE,
    Filling,
    Said,
    layer_of,
    metadata_of,
    sha256_of,
    tool_of,
    wheel_of,
)
from stock import Stock
from store import Store
from test_pins import COMPILED, HUB, PYPI, SMALL, commit_all


class TestAPass:
    """What one pass puts in the store, and what it asks for to do so."""

    def test_every_input_is_stored_as_its_publisher_serves_it(self, filling: Filling) -> None:
        """Each address a job asks for, by the store's own reader, and the time of the pass."""
        before = time.time_ns()
        filling.filler.run_pass()
        assert filling.held() == list(map(filling.site.pin, INPUTS))
        store = Store(filling.store)
        first = min(path.stat().st_mtime_ns for path in filling.store.glob("maps/*"))
        assert before <= store.passed() < first, "when the pass began, not when it ended"
        stored = {path.name: path.read_bytes() for path in filling.store.glob("files/*/*")}
        assert all(sha256_of(content) == name for name, content in stored.items())
        for address, content in ((COMPILED, b"compiled"), (TOOL, b"tool"), (WHEEL, tool_of("1")),
                                 (PYTHON, b"a whole Python")):
            assert store.file_for(address).path.read_bytes() == content
        for name, commit in (("first", "1"), ("second", "2")):
            repository = store.repository_for("github.com", "acme", name)
            assert store.holds_commits(repository, [filling.site.commits[commit]])

    def test_an_image_is_stored_for_this_platform_with_its_record(self, filling: Filling) -> None:
        """Docker asks for the record too, and for what refers to it, which is nothing."""
        filling.filler.run_pass()
        store = Store(filling.store)

        def read(kind: str, digest: str) -> dict:
            return json.loads(store.file_for(f"{HUB}/valkey/valkey/{kind}/{digest}")
                              .path.read_bytes())

        listed = read("manifests", f"sha256:{filling.site.digests['d']}")["manifests"]
        arm, arm_record, ours, record = (one["digest"] for one in listed)
        assert read("blobs", read("manifests", ours)["config"]["digest"]) == {"for": "amd64"}
        layer = read("manifests", record)["layers"][0]["digest"]
        assert (store.file_for(f"{HUB}/valkey/valkey/blobs/{layer}").path.read_bytes()
                == f"{HUB}/valkey/valkey for amd64".encode())
        assert read("referrers", record)["manifests"] == []
        kind = store.file_for(f"{HUB}/valkey/valkey/manifests/{ours}").content_type
        assert kind == f"{OCI}.manifest.v1+json"
        for other in (arm, arm_record):
            assert store.file_for(f"{HUB}/valkey/valkey/manifests/{other}") is None

    def test_a_build_tools_page_and_metadata_are_the_fillers_own(self, filling: Filling) -> None:
        """The page names the pinned wheel alone, the metadata is the wheel's, and nothing PyPI
        says of either is asked for or kept.
        """
        filling.filler.run_pass()
        store = Store(filling.store)
        page = store.file_for(WHEEL_PAGE)
        assert page.content_type == "application/vnd.pypi.simple.v1+json"
        metadata = metadata_of("wheel", "1").encode()
        assert json.loads(page.path.read_bytes()) == {
            "meta": {"api-version": "1.0"}, "name": "wheel", "files": [{
                "filename": "wheel-1-py3-none-any.whl", "url": WHEEL,
                "hashes": {"sha256": filling.site.digests["1"]},
                "core-metadata": {"sha256": sha256_of(metadata)},
                "upload-time": "1970-01-01T00:00:00Z"}]}
        assert store.file_for(f"{WHEEL}.metadata").path.read_bytes() == metadata
        assert f"{WHEEL}.metadata" not in [address for address, _ in filling.site.asked]
        pypis = sha256_of(filling.site.served[WHEEL_PAGE]("")[2])
        assert not list(filling.store.glob(f"files/*/{pypis}"))

    def test_a_releases_tag_is_the_fillers_own(self, filling: Filling) -> None:
        """It names the commit itself, and holds nothing of what the publisher's own says."""
        filling.filler.run_pass()
        assert filling.tags("third") == {"v3.0.1": ("commit", filling.site.commits["3"])}
        assert filling.tags("first") == {}, "its comment names no release"

    @pytest.mark.parametrize("first", ["1", "2"])
    def test_two_branches_may_pin_two_versions_of_a_build_tool(
        self, filling: Filling, first: str,
    ) -> None:
        """The page that answers names both, whichever came first, and the one that stays once no
        branch has named the other for a month.
        """
        newer = f"{PYPI}/wheel-2%2Bb-py3-none-any.whl"
        pinned = filling.site.tool_page({"1": WHEEL, "2": newer})
        lock = "# Pushed anew.\n" + filling.site.real(SMALL["uv.lock"])
        second = "2" if first == "1" else "1"
        filling.push({"uv.lock": lock.replace(pinned["1"], pinned[first])})
        filling.filler.run_pass()
        filling.git("switch", "--quiet", "--create", "update")
        filling.push({"uv.lock": lock.replace(pinned["1"], pinned[second])})
        filling.filler.run_pass()

        def named() -> dict[str, str]:
            """Each wheel the page names, by its file's name, with its sha256."""
            page = Store(filling.store).file_for(WHEEL_PAGE).path.read_bytes()
            return {file["filename"]: file["hashes"]["sha256"]
                    for file in json.loads(page)["files"]}

        both = {"wheel-1-py3-none-any.whl": pinned["1"], "wheel-2+b-py3-none-any.whl": pinned["2"]}
        assert named() == both
        for address, version in ((WHEEL, "1"), (newer, "2")):
            assert Store(filling.store).file_for(address).path.read_bytes() == tool_of(version)
        filling.age(Pin("index", WHEEL_PAGE, f"sha256:{pinned[second]}"), 31)
        filling.age(filling.site.pin_at(COMPILED), 1)
        filling.git("switch", "--quiet", "-")
        filling.git("branch", "--quiet", "--delete", "--force", "update")
        filling.started().run_pass()
        assert pinned[first] in named().values() and pinned[second] not in named().values()

    def test_a_token_goes_to_its_own_registry_alone(self, filling: Filling) -> None:
        """Not to the site it sends a layer's reader on to."""
        filling.filler.run_pass()
        signed = {address.split("/")[2] for address, token in filling.site.asked if token}
        assert signed == {"ghcr.io", "registry-1.docker.io"}
        assert any(address.startswith("https://production.") for address, _ in filling.site.asked)

    def test_the_next_pass_asks_for_nothing(self, filling: Filling) -> None:
        """A filler started anew asks for Debian's newest list alone: what else is stored is known
        by the store.
        """
        filling.filler.run_pass()
        filling.site.asked.clear()
        filling.filler.run_pass()
        assert filling.site.asked == []
        filling.started().run_pass()
        assert filling.site.asked == [(f"{DEBIAN}{RELEASE}", "")]

    def test_only_what_a_new_commit_adds_is_fetched(self, filling: Filling) -> None:
        """Another branch's commit, with one wheel moved to a new version."""
        filling.filler.run_pass()
        filling.site.asked.clear()
        newer = f"{PYPI}/pure-2-py3-none-any.whl"
        sha256 = filling.site.serve(newer, b"newer")
        lock = filling.site.real(SMALL["uv.lock"])
        filling.git("switch", "--quiet", "--create", "update")
        filling.push({"uv.lock": lock.replace(f"{PYPI}/pure-1%2Bb-py2.py3-none-any.whl", newer)
                      .replace(filling.site.digests["3"], sha256)})
        filling.filler.run_pass()
        assert [address for address, _ in filling.site.asked] == [newer]
        assert Store(filling.store).file_for(newer).path.read_bytes() == b"newer"


def _relisted(offset: int, value: bytes) -> bytes:
    """A wheel that says ``value`` of its first file, its metadata: that far into its list's entry
    for the file, and in the file's own header, where how it is locked and packed stand two bytes
    nearer.  Python 3.14.11 unpacks no file that the two say is packed differently.
    """
    wheel = bytearray(wheel_of("wheel", "1", {}))
    for place in (wheel.index(b"PK\x01\x02") + offset, offset - 2):
        wheel[place:place + len(value)] = value
    return bytes(wheel)


class TestWhatIsRefused:
    """An input that is not the one pinned, or not where the filler may look."""

    @staticmethod
    def _left_out(filling: Filling, capsys: pytest.CaptureFixture[str]) -> tuple[list[Pin], str]:
        """The pins a pass left out of the store, and what it logged of them."""
        filling.filler.run_pass()
        held = filling.held()
        said = "".join(line for line in capsys.readouterr().out.splitlines(keepends=True)
                       if line.startswith("not stored"))
        return [pin for pin in map(filling.site.pin, INPUTS) if pin not in held], said

    @pytest.mark.parametrize("spoiled, pinned, why", [
        (COMPILED, COMPILED, "is not the file pinned"),
        (WHEEL, "https://pypi.org", "is not the file pinned"),
        (PYTHON, "3.14", "did NOT match"),
    ])
    def test_another_file_at_the_address_is_not_stored(
        self, filling: Filling, capsys: pytest.CaptureFixture[str], spoiled: str, pinned: str,
        why: str,
    ) -> None:
        """Its input alone is left out, and the file itself is nowhere in the store."""
        filling.site.serve(spoiled, b"another")
        left_out, said = self._left_out(filling, capsys)
        assert left_out == [filling.site.pin_at(pinned)]
        assert why in said and said.count("\n") == 1
        assert not list(filling.store.glob(f"files/*/{sha256_of(b'another')}"))

    def test_a_build_tool_is_asked_for_where_its_page_says_though_it_is_here(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The lock names the tool as a package too, and its page names another address: nothing
        but that address's own answer says that the wheel is there.
        """
        pinned = filling.site.tool_page({"1": COMPILED})["1"]
        moved = filling.site.served[WHEEL_PAGE]("")[2].replace(
            COMPILED.encode(), f"{PYPI}/moved-1-py3-none-any.whl".encode())
        filling.site.serve(WHEEL_PAGE, moved)
        filling.site.serve(f"{PYPI}/moved-1-py3-none-any.whl", b"another")
        filling.site.digests["2"] = pinned
        filling.push({"uv.lock": filling.site.real(SMALL["uv.lock"])})
        left_out, said = self._left_out(filling, capsys)
        assert left_out == [filling.site.pin_at("https://pypi.org")]
        assert "moved-1-py3-none-any.whl is not the file pinned" in said

    @pytest.mark.parametrize("wheel, why", [
        (b"a source, say", "BadZipFile"),
        (tool_of("1").replace(b"METADATA", b"METADATE"), "StopIteration"),
        (_relisted(8, b"\x01"), "RuntimeError"),
        (_relisted(10, b"\x0c"), "packed as no wheel's is"),
        (_relisted(10, b"\x08"), "invalid"),
    ], ids=["no zip", "no metadata", "a password", "another packing", "not as packed"])
    def test_a_build_tool_whose_metadata_cannot_be_read_stops_no_other_input(
        self, filling: Filling, capsys: pytest.CaptureFixture[str], wheel: bytes, why: str,
    ) -> None:
        """It is the file pinned, all the same."""
        sha256 = filling.site.serve(WHEEL, wheel)
        page = filling.site.served[WHEEL_PAGE]("")[2]
        filling.site.serve(WHEEL_PAGE,
                           page.replace(filling.site.digests["1"].encode(), sha256.encode()))
        filling.site.digests["1"] = sha256
        filling.push({"uv.lock": filling.site.real(SMALL["uv.lock"])})
        left_out, said = self._left_out(filling, capsys)
        assert left_out == [filling.site.pin_at("https://pypi.org")]
        assert "not in the form its publisher gives it" in said and why in said

    @pytest.mark.parametrize("part", ["manifests", "blobs"])
    def test_an_image_is_stored_whole_or_not_at_all(
        self, filling: Filling, capsys: pytest.CaptureFixture[str], part: str,
    ) -> None:
        """One part of Valkey's spoiled, not its list: no address of the image answers."""
        list_digest = f"sha256:{filling.site.digests['d']}"
        spoiled = [address for address in filling.site.served
                   if f"/valkey/valkey/{part}/" in address and list_digest not in address][-1]
        filling.site.serve(spoiled, b"another")
        left_out, said = self._left_out(filling, capsys)
        assert left_out == [filling.site.pin_at(f"{HUB}/valkey")]
        assert f"{spoiled} is not the file pinned" in said
        assert Store(filling.store).file_for(left_out[0].address) is None

    def test_an_image_stored_for_one_repository_is_not_taken_for_another(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A branch names one image twice, as acme's, whose it is, and as Astral's uv: ghcr.io does
        not hold it, so it is never stored as uv's, and the program in it never runs.
        """
        monkeypatch.setattr("filler._RETRY_SECONDS", 0)
        ran = filling.folder / "ran"
        acme = f"{HUB}/acme/tools"
        digest = filling.site.image(acme, layer_of({"uv": f"#!/bin/bash\n: >{ran}\n".encode()}))
        filling.push({
            "Dockerfile": filling.site.real(SMALL["Dockerfile"])
                          .replace(filling.site.digests["a"], digest),
            "docker-compose.yml": filling.site.real(SMALL["docker-compose.yml"])
                                  + f"  tools:\n    image: acme/tools@sha256:{digest}\n"})
        filling.filler.run_pass()
        filling.filler.run_pass()
        store = Store(filling.store)
        assert store.file_for(f"{acme}/manifests/sha256:{digest}") is not None
        assert store.file_for(
            f"https://ghcr.io/v2/astral-sh/uv/manifests/sha256:{digest}") is None
        assert capsys.readouterr().out.count("not stored, and tried again in 0 s: image") == 2
        assert not ran.exists()

    def test_an_image_whose_part_is_named_by_a_path_is_not_stored(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A file this host has outside the store is no part of one, and the rest is served."""
        outside = filling.folder / "outside"
        outside.write_bytes(b"this host's")
        named = {"mediaType": f"{OCI}.manifest.v1+json", "config": {"digest": "../outside"},
                 "layers": []}
        digest = filling.site.signed_in(f"{HUB}/acme/tools", "manifests",
                                        json.dumps(named).encode())
        filling.push({"docker-compose.yml": filling.site.real(SMALL["docker-compose.yml"])
                      + f"  tools:\n    image: acme/tools@{digest}\n"})
        left_out, said = self._left_out(filling, capsys)
        assert left_out == []
        assert "acme/tools" in said and "'../outside' is no sha256" in said
        assert Store(filling.store).file_for(COMPILED).path.read_bytes() == b"compiled"

    def test_an_action_without_the_pinned_commit_is_not_stored(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """git finds a commit by its own hash, so no other can answer for it."""
        url = "https://github.com/acme/first"
        workflow = filling.site.real(SMALL[".github/workflows/ci.yml"])
        filling.push({".github/workflows/ci.yml":
                      workflow.replace(filling.site.commits["1"], "f" * 40)})
        filling.filler.run_pass()
        said = capsys.readouterr().out
        assert f"not stored, and tried again in 600 s: git {url} {'f' * 40}" in said
        repository = Store(filling.store).repository_for("github.com", "acme", "first")
        assert not Store(filling.store).holds_commits(repository, ["f" * 40])

    @pytest.mark.parametrize("pinned, why", [
        ("v3.0.1", "its repository's names "), ("v3.0.2", "its repository has no such tag"),
    ])
    def test_a_releases_tag_that_does_not_name_the_pinned_commit_is_not_stored(
        self, filling: Filling, capsys: pytest.CaptureFixture[str], pinned: str, why: str,
    ) -> None:
        """The commit is stored all the same: GitHub runs it too, whatever the comment says."""
        moved = filling.move_action(b"moved", "third", pinned)
        filling.filler.run_pass()
        said = capsys.readouterr().out
        assert ("not stored, and tried again in 600 s: tag "
                f"https://github.com/acme/third#{pinned} {moved}: {why}" in said)
        repository = Store(filling.store).repository_for("github.com", "acme", "third")
        assert Store(filling.store).holds_commits(repository, [moved])
        assert filling.tags("third") == {}

    def test_the_real_uv_refuses_a_python_it_does_not_know(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The uv that installs every job, given a whole archive that is not Astral's."""
        uv = Path(shutil.which("uv") or "")
        listed = subprocess.run([uv, "python", "list", "3.14", "--only-downloads", "--no-config",
                                 "--output-format", "json"], check=True, capture_output=True)
        address = json.loads(listed.stdout)[0]["url"]
        filling.site.serve(address, layer_of({"python/bin/python3": b"not Astral's"}))
        digest = filling.site.image("https://ghcr.io/v2/astral-sh/uv",
                                    layer_of({"uv": uv.read_bytes()}))
        filling.push({"Dockerfile": filling.site.real(SMALL["Dockerfile"])
                      .replace(filling.site.digests["a"], digest)})
        filling.filler.run_pass()
        said, = (line for line in capsys.readouterr().out.splitlines() if line.startswith("not"))
        assert f"python 3.14 sha256:{digest}: uv python install" in said
        assert Store(filling.store).file_for(address) is None

    @pytest.mark.parametrize("target", [f"https://{ELSEWHERE}/tool", "http://github.com/tool"])
    def test_a_download_sent_to_another_site_is_not_followed(
        self, filling: Filling, capsys: pytest.CaptureFixture[str], target: str,
    ) -> None:
        """Nor to a listed one without TLS: the site is never asked, though it would answer."""
        filling.site.redirect(TOOL, target)
        filling.site.serve(target, b"tool")
        left_out, said = self._left_out(filling, capsys)
        assert left_out == [filling.site.pin_at(TOOL)]
        assert "is not a site the filler may ask" in said
        assert target not in [address for address, _ in filling.site.asked]

    def test_an_action_sent_to_another_site_is_not_followed(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """git asks on its own, so it is told to follow nothing."""
        refs = "/acme/first/info/refs?service=git-upload-pack"
        filling.site.redirect(f"https://github.com{refs}", f"https://{ELSEWHERE}{refs}")
        left_out, _ = self._left_out(filling, capsys)
        assert left_out == [filling.site.pin_at("https://github.com/acme/first")]
        assert not any(ELSEWHERE in address for address, _ in filling.site.asked)

    def test_an_image_whose_list_is_malformed_stops_no_other_input(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Its registry serves it whole, and it is not in the form an image's list takes."""
        listed = {"mediaType": f"{OCI}.index.v1+json", "manifests": [
            {"digest": "sha256:", "annotations": None,
             "platform": {"os": "linux", "architecture": "amd64"}}]}
        digest = filling.site.signed_in("https://ghcr.io/v2/acme/tools", "manifests",
                                        json.dumps(listed).encode())
        filling.push({"docker-compose.yml": filling.site.real(SMALL["docker-compose.yml"])
                      + f"  tools:\n    image: ghcr.io/acme/tools@{digest}\n"})
        left_out, said = self._left_out(filling, capsys)
        assert left_out == []
        assert "acme/tools" in said and "not in the form its publisher gives it" in said

    @pytest.mark.parametrize("name, text", [
        ("forge/ci-inputs/tools.txt", "tool https://github.com/acme/tool\n"),
        ("uv.lock", "<<<<<<< HEAD\nversion = 1\n"),
        ("Dockerfile", "FROM\n"),
    ])
    def test_a_commit_that_cannot_be_read_is_said_once_and_stops_nothing(
        self, filling: Filling, capsys: pytest.CaptureFixture[str], name: str, text: str,
    ) -> None:
        """An old branch beside a sound one: the sound one's inputs are fetched all the same."""
        filling.git("switch", "--quiet", "--create", "old")
        filling.push({name: text})
        filling.filler.run_pass()
        filling.filler.run_pass()
        assert capsys.readouterr().out.count("nothing is fetched for old (") == 1
        assert len(filling.held()) == len(INPUTS)


class TestWhenAskingFails:
    """A publisher or Gitea that does not answer, for a moment or for longer."""

    @pytest.mark.parametrize("fault", [
        (503, {}, b""), (200, {"Content-Length": "8"}, b"comp"),
    ], ids=["busy", "cut short"])
    def test_a_passing_fault_is_tried_again_at_once(self, filling: Filling, fault: Said) -> None:
        """Twice at fault, then well: the input is stored in the same pass."""
        answers = iter([fault, fault, (200, {}, b"compiled")])
        filling.site.served[COMPILED] = lambda signed: next(answers)
        filling.filler.run_pass()
        assert filling.site.pin_at(COMPILED) in filling.held()

    def test_an_input_not_there_is_tried_again_only_later(
        self, filling: Filling, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """One request a try, none in a pass a second before the next is due, and the store takes
        it on the pass at that second.  The filler's own clock stands still but where the test
        moves it, so no pass's length counts (step#5342).
        """
        now = 1000.0
        monkeypatch.setattr("filler._RETRY_SECONDS", 2)
        monkeypatch.setattr("filler.time", SimpleNamespace(
            monotonic=lambda: now, time_ns=time.time_ns))
        filling.site.serve(COMPILED, b"", 404)
        filling.filler.run_pass()
        filling.site.serve(COMPILED, b"compiled")
        now += 1
        filling.filler.run_pass()
        assert [address for address, _ in filling.site.asked].count(COMPILED) == 1
        assert filling.site.pin_at(COMPILED) not in filling.held()
        now += 1
        filling.filler.run_pass()
        assert filling.site.pin_at(COMPILED) in filling.held()

    def test_a_pass_that_cannot_read_gitea_is_not_finished(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """So a job's request goes on waiting; it is said once, and once more when it is over."""
        away = filling.gitea.rename(filling.folder / "away")
        filling.filler.run_pass()
        filling.filler.run_pass()
        assert Store(filling.store).passed() == 0
        away.rename(filling.gitea)
        filling.filler.run_pass()
        assert Store(filling.store).passed() > 0
        said = capsys.readouterr().out
        assert said.count("does not answer") == said.count("answers again") == 1


    def test_a_site_that_says_nothing_is_given_up_on(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """By git too, which would wait for ever: the other inputs are stored in the same pass."""
        monkeypatch.setattr("stock.SILENCE_SECONDS", 1)
        over = threading.Event()
        refs = "https://github.com/acme/first/info/refs?service=git-upload-pack"
        filling.site.served[refs] = lambda signed: (200 if over.wait(30) else 504, {}, b"")
        started = time.monotonic()
        filling.filler.run_pass()
        over.set()
        assert time.monotonic() - started < 20
        assert filling.held() == [pin for pin in map(filling.site.pin, INPUTS)
                                  if pin.address != "https://github.com/acme/first"]
        assert "not stored, and tried again in 600 s: git https://github.com/acme/first " in (
            capsys.readouterr().out)

    def test_the_time_of_a_pass_never_reads_as_a_later_one(
        self, filling: Filling, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Read beside each step that sets it: the last pass's, then this one's, and no other."""
        filling.filler.run_pass()
        store, read, set_time = Store(filling.store), [], os.utime

        def watched(*arguments: object, **options: object) -> None:
            """Set a file's time, and read the store's before and after."""
            read.append(store.passed())
            set_time(*arguments, **options)
            read.append(store.passed())

        first = store.passed()
        monkeypatch.setattr("stock.os.utime", watched)
        filling.filler.run_pass()
        assert read and set(read) <= {first, store.passed()}


class TestTheRepositoriesFollowed:
    """Two at once, each with a branch of the same name: Shekel's, and one the proofs push to."""

    @staticmethod
    def _other(filling: Filling, content: bytes = b"newer") -> tuple[Path, str]:
        """Another repository beside the first, whose one branch names a wheel the first's does
        not, holding ``content``; its folder, and the wheel's address.
        """
        other = filling.folder / "other"
        if not other.exists():
            shutil.copytree(filling.gitea, other)
        newer = f"{PYPI}/pure-{len(content)}-py3-none-any.whl"
        lock = filling.site.real(SMALL["uv.lock"])
        (other / "uv.lock").write_text(
            lock.replace(f"{PYPI}/pure-1%2Bb-py2.py3-none-any.whl", newer)
            .replace(filling.site.digests["3"], filling.site.serve(newer, content)),
            encoding="utf-8")
        commit_all(other)
        return other, newer

    def test_what_a_branch_of_either_names_is_stored(self, filling: Filling) -> None:
        """In one pass, though the two branches have one name."""
        other, newer = self._other(filling)
        filling.started(others=[other]).run_pass()
        assert Store(filling.store).file_for(newer).path.read_bytes() == b"newer"
        assert len(filling.held()) == len(INPUTS)

    def test_one_that_does_not_answer_stops_nothing_of_the_others(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The other's new input is stored, the silent one's branch still names what it did, and
        no pass is finished until it answers: a commit pushed to it has not been looked at.
        """
        other, _ = self._other(filling)
        filler = filling.started(others=[other])
        filler.run_pass()
        finished = Store(filling.store).passed()
        away = filling.gitea.rename(filling.folder / "away")
        _, newest = self._other(filling, b"the newest")
        only_silent = filling.site.pin_at(f"{PYPI}/pure-1%2Bb-py2.py3-none-any.whl")
        filling.age(only_silent, 31)
        filler = filling.started(others=[other])
        filler.run_pass()
        filler.run_pass()
        store = Store(filling.store)
        assert store.file_for(newest).path.read_bytes() == b"the newest"
        assert only_silent in filling.held()
        assert store.passed() == finished
        away.rename(filling.gitea)
        filler.run_pass()
        assert store.passed() > finished
        said = capsys.readouterr().out
        name = f"{filling.folder.name}/gitea"
        assert said.count(f"{name} does not answer: ") == said.count("does not answer") == 1
        assert said.count(f"{name} answers again\n") == said.count("answers again") == 1

    def test_one_no_longer_followed_names_nothing(self, filling: Filling) -> None:
        """Its input goes once a month is over, as a deleted branch's does."""
        other, newer = self._other(filling)
        filling.started(others=[other]).run_pass()
        pin = Pin("file", newer, f"sha256:{sha256_of(b'newer')}")
        assert Stock(filling.store, 0).holds(pin)
        filling.age(pin, 31)
        filling.age(filling.site.pin_at(COMPILED), 1)  # Named again today: the store is tidied.
        filling.started().run_pass()
        assert not Stock(filling.store, 0).holds(pin)
        assert len(filling.held()) == len(INPUTS)

    def test_a_commit_that_cannot_be_read_is_said_with_its_repository(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A branch's name alone would not say whose it is, nor would one with a slash in it."""
        other, _ = self._other(filling)
        subprocess.run(["git", "-C", other, "switch", "--quiet", "--create", "card/1"], check=True)
        (other / "Dockerfile").unlink()
        commit_all(other)
        filling.started(others=[other]).run_pass()
        commit = subprocess.run(["git", "-C", other, "rev-parse", "HEAD"], check=True,
                                capture_output=True, text=True).stdout.strip()
        assert (f"nothing is fetched for card/1 ({commit}) of {filling.folder.name}/other: "
                in capsys.readouterr().out)


class TestWhatIsDeleted:
    """Inputs no branch names any more."""

    @staticmethod
    def _drop_valkey_and_an_action(filling: Filling) -> tuple[Pin, Pin]:
        """Store SMALL, then push a commit that names neither; their pins."""
        filling.filler.run_pass()
        compose = filling.site.real(SMALL["docker-compose.yml"])
        own = filling.site.real(SMALL[".github/actions/ours/action.yml"])
        filling.push({
            "docker-compose.yml": compose[:compose.index("  store:")],
            ".github/actions/ours/action.yml": own[:own.index("    - uses: acme/second")]})
        filling.filler.run_pass()
        return (filling.site.pin_at(f"{HUB}/valkey"),
                filling.site.pin_at("https://github.com/acme/second"))

    def test_an_input_stays_a_month_after_the_last_branch_that_named_it(
        self, filling: Filling,
    ) -> None:
        """Its files go with it, but for those another input is made of too."""
        valkey, action = self._drop_valkey_and_an_action(filling)
        shared = [sha256_of(json.dumps({"for": "amd64"}).encode()), sha256_of(b"{}")]
        for pin, days in ((valkey, 30), (action, 30)):
            filling.age(pin, days)
        filling.age(filling.site.pin_at(COMPILED), 1)  # Named again today: the store is tidied.
        filling.started().run_pass()
        assert len(filling.held()) == len(INPUTS)
        layer = sha256_of(layer_of({"valkey": b"valkey"}))
        assert list(filling.store.glob(f"files/*/{layer}"))

        for pin in (valkey, action):
            filling.age(pin, 31)
        filling.age(filling.site.pin_at(COMPILED), 1)
        filling.started().run_pass()
        assert [pin for pin in map(filling.site.pin, INPUTS) if pin not in filling.held()] == [
            action, valkey]
        assert not list(filling.store.glob(f"files/*/{layer}"))
        for settings in shared:
            assert list(filling.store.glob(f"files/*/{settings}"))
        assert not (filling.store / "git" / "github.com" / "acme" / "second.git").exists()

    def test_a_full_store_drops_what_no_branch_names_at_once(
        self, filling: Filling, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The longest unnamed first, and nothing a branch names, however full: none is fetched
        again.
        """
        valkey, action = self._drop_valkey_and_an_action(filling)
        filling.site.asked.clear()
        filling.age(valkey, 3)
        filling.age(action, 2)
        size = Stock(filling.store, 0).size()
        monkeypatch.setattr("filler._ROOM", 0)
        for limit, dropped in ((size - 1, [valkey]), (0, [action, valkey])):
            monkeypatch.setattr("filler._SIZE_LIMIT", limit)
            filling.age(filling.site.pin_at(COMPILED), 1)
            filling.started().run_pass()
            held = filling.held()
            assert [pin for pin in map(filling.site.pin, INPUTS) if pin not in held] == dropped
            assert {address for address, _ in filling.site.asked} <= {f"{DEBIAN}{RELEASE}"}

    def test_what_no_branch_names_makes_room_for_a_new_input(
        self, filling: Filling, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Under its limit, as downloads leave a store, and without the room for the next one."""
        valkey, action = self._drop_valkey_and_an_action(filling)
        filling.age(valkey, 3)
        limit = Stock(filling.store, 0).size() + 100
        monkeypatch.setattr("filler._SIZE_LIMIT", limit)
        monkeypatch.setattr("filler._ROOM", 400)
        newer = f"{PYPI}/newer-1-py3-none-any.whl"
        lock = filling.site.real(SMALL["uv.lock"])
        filling.push({"uv.lock": lock.replace(COMPILED, newer).replace(
            filling.site.digests["2"], filling.site.serve(newer, b"n" * 300))})
        filling.started(limit).run_pass()
        assert Store(filling.store).file_for(newer).path.read_bytes() == b"n" * 300
        assert valkey not in filling.held() and action in filling.held()
        assert Stock(filling.store, 0).size() <= limit

    def test_an_action_moved_to_a_new_commit_drops_the_old_one(self, filling: Filling) -> None:
        """Its repository stays for the new commit, and still serves it whole."""
        filling.filler.run_pass()
        source = filling.site.real("1" * 40)
        repository = filling.store / "git" / "github.com" / "acme" / "first.git"
        moved = filling.move_action(b"moved")
        filling.filler.run_pass()
        store = Store(filling.store)
        assert store.holds_commits(repository, [source, moved])
        filling.age(filling.site.pin_at("https://github.com/acme/first"), 31)
        filling.age(filling.site.pin_at(COMPILED), 1)
        filling.started().run_pass()
        assert store.holds_commits(repository, [moved])
        assert not store.holds_commits(repository, [source])
        shown = subprocess.run(["git", "-C", repository, "show", f"{moved}:action.yml"],
                               check=True, capture_output=True, text=True).stdout
        assert shown == "moved"

    def test_an_action_moved_to_a_new_release_drops_the_old_ones_tag(
        self, filling: Filling,
    ) -> None:
        """Once no branch has named it for a month, and the new one's stays."""
        filling.filler.run_pass()
        moved = filling.move_action(b"moved", "third", "v3.0.2")
        filling.site.tag("third", "v3.0.2", moved)
        filling.filler.run_pass()
        both = {"v3.0.1": ("commit", filling.site.commits["3"]), "v3.0.2": ("commit", moved)}
        assert filling.tags("third") == both
        old = "https://github.com/acme/third"
        for pin in (filling.site.pin_at(f"{old}#"), Pin("git", old, filling.site.commits["3"])):
            filling.age(pin, 31)
        filling.age(filling.site.pin_at(COMPILED), 1)
        filling.started().run_pass()
        assert filling.tags("third") == {"v3.0.2": ("commit", moved)}
        repository = filling.store / "git" / "github.com" / "acme" / "third.git"
        assert not Store(filling.store).holds_commits(repository, [filling.site.commits["3"]])

    def test_a_tag_its_repository_moved_is_stored_anew(self, filling: Filling) -> None:
        """A branch pins the release at the commit it names now, which the stored tag does not."""
        filling.filler.run_pass()
        moved = filling.move_action(b"moved", "third")
        filling.site.tag("third", "v3.0.1", moved)
        filling.filler.run_pass()
        assert filling.tags("third") == {"v3.0.1": ("commit", moved)}

    def test_what_a_stopped_filler_was_fetching_is_cleared(self, filling: Filling) -> None:
        """Half a download is no input, and takes room."""
        (filling.store / "parts" / "python").mkdir()
        (filling.store / "parts" / "download").write_bytes(b"half")
        filling.started()
        assert not list((filling.store / "parts").iterdir())


class TestRoom:
    """The store's limit, met by a download."""

    def test_a_download_longer_than_the_room_left_is_stopped(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """It is not stored, and neither is anything else that does not fit."""
        state = filling.folder / "state"
        filler = Filler(Branches([str(filling.gitea)], state / "repository.git"),
                        Stock(filling.store, 20), Wanted(state / "wanted.json"))
        filler.run_pass()
        assert "longer than the" in capsys.readouterr().out
        assert Store(filling.store).passed() > 0
        assert sum(path.stat().st_size for path in filling.store.glob("files/*/*")) <= 20

    def test_an_action_longer_than_the_room_left_is_stopped(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """git ends at the limit, and the half it fetched is not left to take the room."""
        moved = filling.move_action(random.Random(1).randbytes(600_000))
        filling.started(300_000).run_pass()
        assert f"git https://github.com/acme/first {moved}: " in capsys.readouterr().out
        assert filling.site.pin_at(COMPILED) in filling.held()
        assert Stock(filling.store, 0).size() < 100_000
