"""Debian's packages in the store, over the small commit's ``apt-get`` steps and a stand-in Debian
(``stand_in.py``), whose apt is a stand-in too.

The commit's three steps install or upgrade ``openssl``, ``libpq-dev``, ``g++`` and ``libpq5``.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from stand_in import DEBIAN, INPUTS, PYTHON_LAYERS, RELEASE, Filling, layer_of
from stock import Stock
from store import Store
from test_pins import HUB, SMALL

HERE = Path(__file__).resolve().parent
DAY = 24 * 60 * 60
NEWER = {"openssl": "3.5-2", "libpq-dev": "17-1", "g++": "14-1", "libpq5": "17-1"}


def _asked(filling: Filling) -> list[str]:
    """What the filler asked Debian for since this was last called, in order."""
    asked = [address.removeprefix(DEBIAN) for address, _ in filling.site.asked
             if address.startswith(DEBIAN)]
    filling.site.asked.clear()
    return asked


def _made_ago(filling: Filling, days: float) -> None:
    """Say that the packages were last fetched that many days ago."""
    then = time.time() - days * DAY
    os.utime(filling.store / "maps" / "debian.json", (then, then))


def _served(filling: Filling, addresses: dict[str, str]) -> dict[str, bytes | None]:
    """What a job is given at each of ``addresses``, by the same names; None when refused."""
    store = Store(filling.store)
    files = {name: store.file_for(address) for name, address in addresses.items()}
    return {name: file and file.path.read_bytes() for name, file in files.items()}


def _published(filling: Filling, addresses: dict[str, str]) -> dict[str, bytes]:
    """What Debian itself serves at each of ``addresses``, by the same names."""
    return {name: filling.site.served[address.replace("http:", "https:", 1)]("")[2]
            for name, address in addresses.items()}


@pytest.fixture(name="debian")
def _debian(filling: Filling) -> dict[str, str]:
    """The address of each file of the Debian served at first, by its name."""
    return filling.site.debian(NEWER | {"openssl": "3.5-1"})


class TestWhatIsStored:
    """What a job's apt is answered with."""

    def test_each_file_is_stored_at_the_address_apt_asks_by(
        self, filling: Filling, debian: dict[str, str],
    ) -> None:
        """Over plain HTTP, as the Dockerfile's apt asks, though the filler asked over TLS."""
        filling.filler.run_pass()
        assert _served(filling, debian) == _published(filling, debian)
        assert len(debian) == 6 and "/g%2b%2b_14-1_amd64.deb" in debian["g++"]
        assert not any(address.startswith("http:") for address, _ in filling.site.asked)
        assert len(_asked(filling)) == 6, "each once, whatever the number of steps"

    def test_a_package_no_step_installs_is_not_stored(self, filling: Filling) -> None:
        """Debian has tens of thousands."""
        served = filling.site.debian(NEWER | {"unwanted": "1-1"})
        filling.filler.run_pass()
        assert [name for name, content in _served(filling, served).items()
                if content is None] == ["unwanted"]

    def test_a_new_step_is_fetched_for_at_once(
        self, filling: Filling, debian: dict[str, str],
    ) -> None:
        """Another branch's, the same day, on an image of its own: the steps of both run on one set
        of lists.
        """
        debian = filling.site.debian(NEWER | {"openssl": "3.5-1", "zlib1g": "1-1"})
        filling.filler.run_pass()
        _asked(filling)
        filling.git("switch", "--quiet", "--create", "more")
        image = filling.site.image(f"{HUB}/library/python", *PYTHON_LAYERS,
                                   layer_of({"more": b""}))
        filling.push({"Dockerfile": filling.site.real(SMALL["Dockerfile"])
                      .replace(filling.site.digests["b"], image)
                      .replace("libpq-dev g++", "libpq-dev zlib1g")})
        filling.filler.run_pass()
        assert _asked(filling) == [RELEASE, debian["zlib1g"].rpartition("/debian/")[2]]
        assert _served(filling, debian) == _published(filling, debian)
        filling.filler.run_pass()
        assert _asked(filling) == []


class TestEachDay:
    """The refresh, by the age of what is stored."""

    @pytest.mark.usefixtures("debian")
    def test_a_days_old_copy_is_fetched_anew_and_not_before(self, filling: Filling) -> None:
        """Only what changed is downloaded, and a job sees the new list and package."""
        filling.filler.run_pass()
        _asked(filling)
        newer = filling.site.debian(NEWER)
        _made_ago(filling, 0.99)
        filling.filler.run_pass()
        assert _asked(filling) == []
        _made_ago(filling, 1.01)
        filling.filler.run_pass()
        changed = [newer[name].rpartition("/debian/")[2]
                   for name in ("release", "list", "openssl")]
        assert sorted(_asked(filling)) == sorted(changed)
        assert _served(filling, newer) == _published(filling, newer)

    def test_a_build_under_way_still_finds_the_files_it_began_on(
        self, filling: Filling, debian: dict[str, str],
    ) -> None:
        """Its list and its packages, for one refresh more; then they go, and their files too."""
        filling.filler.run_pass()
        before = _published(filling, debian) | {"release": None}
        for day in range(2):
            newer = filling.site.debian(NEWER | {"openssl": f"3.5-{day + 2}"})
            _made_ago(filling, 1.01)
            filling.filler.run_pass()
            served = _served(filling, debian)
            assert served["release"] == _published(filling, newer)["release"]
            kept = before if day == 0 else before | {"list": None, "openssl": None}
            assert served | {"release": None} == kept

        Stock(filling.store, 0).tidy(set())
        day_before = newer["openssl"].replace("3.5-3", "3.5-2")
        kept = newer | {"day before": day_before, "older": debian["openssl"]}
        assert _served(filling, kept) == _published(filling, kept) | {"older": None}
        assert len(list(filling.store.glob("files/*/*"))) == len(kept) - 1 + 2, "two old lists"


class TestWhenItCannotBeFetched:
    """Debian out of reach, or not what its signature and its lists say."""

    @pytest.mark.parametrize("fault, why", [
        ("release gone", f"{DEBIAN}{RELEASE}: HTTP Error 404"),
        ("release not signed", "apt-get update: E: The repository is not signed."),
        ("list", "apt-get update: E: Failed to fetch"),
        ("openssl gone", "openssl_3.5-2_amd64.deb: HTTP Error 404"),
        ("openssl", "apt-get upgrade -y openssl: E: Failed to fetch"),
    ])
    def test_the_last_ones_stay_whole_until_debian_is_well_again(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch, fault: str, why: str,
    ) -> None:
        """A job is answered as before the fault, and then with the newest."""
        monkeypatch.setattr("filler._RETRY_SECONDS", 0)
        older = filling.site.debian(NEWER | {"openssl": "3.5-1"})
        filling.filler.run_pass()
        before = _published(filling, older)
        newer = filling.site.debian(NEWER, "altered" if "signed" in fault else "signed")
        if "signed" not in fault:
            name, _, gone = fault.partition(" ")
            address = newer[name].replace("http:", "https:", 1)
            filling.site.serve(address, b"another", 404 if gone else 200)
        _made_ago(filling, 1.01)
        capsys.readouterr()

        filling.filler.run_pass()
        assert _served(filling, older) == before
        said, = (line for line in capsys.readouterr().out.splitlines()
                 if line.startswith("Debian"))
        assert said.startswith("Debian's packages not fetched anew, and tried again in 0 s: ")
        assert why in said

        newer = filling.site.debian(NEWER)
        filling.filler.run_pass()
        assert _served(filling, newer) == _published(filling, newer)

    def test_debian_is_not_asked_again_at_once(self, filling: Filling) -> None:
        """One request, for the list it does not have, and none in the next pass."""
        filling.site.serve(f"{DEBIAN}{RELEASE}", b"", 404)
        filling.filler.run_pass()
        filling.filler.run_pass()
        assert _asked(filling) == [RELEASE]

    def test_a_step_apt_refuses_is_left_out_and_stops_no_other(
        self, filling: Filling, debian: dict[str, str], capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A package Debian does not have: said once, and not asked after until the next day."""
        filling.git("switch", "--quiet", "--create", "wrong")
        filling.push({"Dockerfile": filling.site.real(SMALL["Dockerfile"])
                      .replace("install -y libpq5", "install -y nosuch")})
        filling.filler.run_pass()
        filling.filler.run_pass()
        assert _served(filling, debian) == _published(filling, debian)
        said = capsys.readouterr().out
        assert said.count("apt-get install -y nosuch: E: Unable to locate package nosuch") == 1

    def test_a_step_waits_for_the_image_it_runs_on(
        self, filling: Filling, debian: dict[str, str], monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Nothing is asked of Debian before it, and no other step waits with it."""
        monkeypatch.setattr("filler._RETRY_SECONDS", 0)
        address = filling.site.pin_at(f"{HUB}/library/python").address
        answer = filling.site.served[address]
        filling.site.serve(address, b"", 404)
        filling.filler.run_pass()
        assert _asked(filling) == [] and not (filling.store / "maps" / "debian.json").exists()
        filling.site.served[address] = answer
        filling.git("switch", "--quiet", "--create", "waits")
        filling.push({"Dockerfile": filling.site.real(SMALL["Dockerfile"])
                      .replace(filling.site.digests["b"], "f" * 64)})
        filling.filler.run_pass()
        assert _served(filling, debian) == _published(filling, debian), "the other branch's steps"

    @pytest.mark.parametrize("program, why", [
        (None, "the sandbox did not start: "),
        ("#!/bin/bash\necho 'no namespaces here' >&2; exit 1\n", "did not start: no namespaces"),
        ("#!/bin/bash\nkill -9 $$\n", "the sandbox did not start: "),
    ], ids=["not installed", "refused", "killed"])
    def test_a_sandbox_that_does_not_start_is_said_and_stops_no_other_input(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch, program: str | None, why: str,
    ) -> None:
        """The log says why, and every input a commit pins is stored all the same."""
        bwrap = filling.folder / "bin" / "bwrap"
        if program is None:
            bwrap.unlink()
            monkeypatch.setattr("debian.SANDBOX", (str(bwrap),))
        else:
            bwrap.write_text(program, encoding="utf-8")
        filling.filler.run_pass()
        assert why in capsys.readouterr().out
        in_git = sum(pin.kind in ("git", "tag") for pin in INPUTS)
        assert len(filling.held()) == len(list(filling.store.glob("maps/*"))) + in_git


class TestTheImage:
    """The files apt runs among: the image's own, as Docker would lay them."""

    @pytest.mark.parametrize("layer, why", [
        (layer_of({"../.wh.victim": b""}), "deletes a file outside itself: ../.wh.victim"),
        (layer_of({"../victim": b"gone"}), "does not unpack: '../victim' would be extracted to"),
        (b"no archive", "does not unpack: "),
    ], ids=["deletes", "writes", "no archive"])
    def test_an_image_that_reaches_outside_itself_or_does_not_unpack_is_refused(
        self, filling: Filling, capsys: pytest.CaptureFixture[str], layer: bytes, why: str,
    ) -> None:
        """Nothing of this computer's is touched, and the filler goes on."""
        victim = filling.store / "parts" / "victim"
        victim.write_text("here", encoding="utf-8")
        digest = filling.site.image(f"{HUB}/library/python", layer)
        filling.push({"Dockerfile": filling.site.real(SMALL["Dockerfile"])
                      .replace(filling.site.digests["b"], digest)})
        filling.filler.run_pass()
        assert f"the image {why}" in capsys.readouterr().out
        assert victim.read_text(encoding="utf-8") == "here"


class TestTheirAge:
    """``debian.py STORE``, whose failure is what tells Josh."""

    @pytest.mark.parametrize("days, status, said", [
        (None, 1, "Debian's packages have never been fetched.  The app image"),
        (1.9, 0, "Debian's packages were last fetched 1.9 days ago"),
        (2.1, 1, "Debian's packages were last fetched 2.1 days ago.  The app image"),
    ])
    def test_over_two_days_is_a_failure(
        self, filling: Filling, days: float | None, status: int, said: str,
    ) -> None:
        """By the Python and the flags its unit runs it with."""
        if days is not None:
            filling.filler.run_pass()
            _made_ago(filling, days)
        ran = subprocess.run([sys.executable, "-EsB", HERE / "debian.py", filling.store],
                             check=False, capture_output=True, text=True, timeout=60)
        assert ran.returncode == status
        assert (ran.stderr if status else ran.stdout).startswith(said)
