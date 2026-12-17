"""The filler, over a small commit whose every input a stand-in for the publishers serves.

The stand-in is an HTTP proxy that answers for every site, under a certificate only these tests
trust, so the filler's own program asks for the publishers' real addresses and nothing reaches the
internet.  The commit is ``test_pins.py``'s, its made-up digests changed for what is served's.
"""

import gzip
import hashlib
import io
import json
import shutil
import socket
import subprocess
import tarfile
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from filler import Branches, Filler, Wanted
from pins import Pin
from publishers import FILLER_SITES
from server import InputsHandler, InputsServer
from stock import Stock
from store import Store, pinned_ref
from test_pins import COMPILED, HUB, PYPI, SMALL, SMALL_PINS, commit_all

TOOL = "https://github.com/acme/tool/releases/download/@1/tool"
WHEEL = f"{PYPI}/wheel-1-py3-none-any.whl"
PYTHON = ("https://releases.astral.sh/github/python-build-standalone/releases/download/2026/"
          "cpython-3.14.1%2B2026-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz")
OCI = "application/vnd.oci.image"
# A site no filler may ask, which the stand-in would answer for all the same.
ELSEWHERE = "elsewhere.example"
# What the stand-in says to a request: a status, headers and a body.
Said = tuple[int, dict[str, str], bytes]


def _hex(content: bytes) -> str:
    """The sha256 of ``content``."""
    return hashlib.sha256(content).hexdigest()


def _layer(name: str, content: bytes) -> bytes:
    """An image's layer holding one program."""
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as layer:
        member = tarfile.TarInfo(name)
        member.size = len(content)
        layer.addfile(member, io.BytesIO(content))
    return gzip.compress(packed.getvalue(), 1, mtime=0)


def _stub_uv(python: bytes) -> bytes:
    """A program that answers as uv does, knowing one Python: its address and its sha256."""
    listed = json.dumps([{"url": PYTHON}])
    file = PYTHON.rpartition("/releases/download/")[2].replace("%2B", "+")
    return f"""#!/bin/bash
set -eu
[[ $UV_OFFLINE == 1 && $3 == 3.14 ]]
[[ $2 == list ]] && {{ echo '{listed}'; exit; }}
[[ $2 == install && $5 == --mirror ]]
echo "{_hex(python)}  ${{6#file://}}/{file}" | sha256sum --check --quiet
""".encode()


class Publishers(InputsHandler):
    """Every site at once: what ``served`` says for an address, or a repository git asks for."""

    def do_GET(self) -> None:
        """Note the request, then answer it."""
        address = self._address() or self.path
        signed = self.headers.get("Authorization", "")
        self.server.asked.append((address, signed))
        answer = self.server.served.get(address)
        if answer is None:
            super().do_GET()
            return
        status, headers, body = answer(signed)
        self.send_response_only(status)
        for name, value in ({"Content-Length": str(len(body))} | headers).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True


class Site:
    """The stand-in and what it serves, whose ``digests`` say what the made-up ones stand for."""

    def __init__(self, server: InputsServer, repositories: Path) -> None:
        """Serve every input SMALL names."""
        self._server = server
        self._repositories = repositories
        self.asked: list[tuple[str, str]] = []
        self.served: dict[str, Callable[[str], Said]] = {}
        server.asked, server.served = self.asked, self.served
        python = b"a whole Python"
        self.digests = {
            "1": self._tool_page(), "2": self.serve(COMPILED, b"compiled"),
            "3": self.serve(f"{PYPI}/pure-1%2Bb-py2.py3-none-any.whl", b"pure"),
            "4": self.serve(f"{PYPI}/source_only.tar.gz", b"source"),
            "5": self._released(TOOL, b"tool"),
            "a": self.image("https://ghcr.io/v2/astral-sh/uv", _layer("uv", _stub_uv(python))),
            "b": self.image(f"{HUB}/library/python", _layer("python", b"shared")),
            "c": self.image(f"{HUB}/library/postgres", _layer("postgres", b"one")),
            "d": self.image(f"{HUB}/valkey/valkey", _layer("valkey", b"valkey")),
            "e": self.image(f"{HUB}/library/postgres", _layer("postgres", b"two")),
        }
        self.commits = {"1": self._action("first"), "2": self._action("second")}
        self.serve(PYTHON, python)

    def serve(self, address: str, body: bytes, status: int = 200, **headers: str) -> str:
        """Serve ``body`` at ``address``, and return its sha256."""
        self.served[address] = lambda signed: (status, headers, body)
        return _hex(body)

    def redirect(self, address: str, target: str) -> None:
        """Send whoever asks for ``address`` on to ``target``."""
        self.serve(address, b"", 302, Location=target)

    def _released(self, address: str, body: bytes) -> str:
        """Serve ``body`` as GitHub does a release's file, from a store of its own."""
        stored = f"https://release-assets.githubusercontent.com/{_hex(body)}"
        self.redirect(address, stored)
        return self.serve(stored, body)

    def _tool_page(self) -> str:
        """Serve the page of the build tool ``wheel``, and of its two files the one pinned."""
        sha256 = self.serve(WHEEL, b"the tool")
        metadata = self.serve(f"{WHEEL}.metadata", b"its metadata")
        files = [{"url": f"{PYPI}/wheel-0-py3-none-any.whl", "hashes": {"sha256": "0" * 64}},
                 {"url": WHEEL, "hashes": {"sha256": sha256},
                  "core-metadata": {"sha256": metadata}}]
        self.serve("https://pypi.org/simple/wheel/", json.dumps({"files": files}).encode())
        return sha256

    def image(self, repository: str, layer: bytes) -> str:
        """Serve an image for two platforms, with a record of how each was built; its digest."""
        listed = []
        for platform in ("arm64", "amd64"):
            image = self._manifest(repository, json.dumps({"for": platform}).encode(), layer)
            record = self._manifest(repository, b"{}", f"{repository} for {platform}".encode())
            listed += [
                {"digest": image, "platform": {"os": "linux", "architecture": platform}},
                {"digest": record, "platform": {"os": "unknown", "architecture": "unknown"},
                 "annotations": {"vnd.docker.reference.digest": image}}]
        body = json.dumps({"mediaType": f"{OCI}.index.v1+json", "manifests": listed}).encode()
        return self._signed_in(repository, "manifests", body).removeprefix("sha256:")

    def _manifest(self, repository: str, config: bytes, layer: bytes) -> str:
        """Serve one image's manifest, settings and layer; the manifest's digest."""
        blobs = [{"digest": self._signed_in(repository, "blobs", blob)}
                 for blob in (config, layer)]
        return self._signed_in(repository, "manifests", json.dumps(
            {"mediaType": f"{OCI}.manifest.v1+json", "config": blobs[0], "layers": blobs[1:]},
        ).encode())

    def _signed_in(self, repository: str, kind: str, body: bytes) -> str:
        """Serve ``body`` by its digest to whoever has signed in, a layer from another site."""
        host, _, name = repository.removeprefix("https://").partition("/v2/")
        realm = "https://ghcr.io/token" if host == "ghcr.io" else "https://auth.docker.io/token"
        self.serve(f"{realm}?service=images&scope=repository%3A{name.replace('/', '%2F')}%3Apull",
                   json.dumps({"token": f"for {name}"}).encode())
        ask = f'Bearer realm="{realm}",service="images",scope="repository:{name}:pull"'
        digest = f"sha256:{_hex(body)}"
        store = f"https://production.cloudfront.docker.com/{name}/{digest}"
        self.serve(store, body)

        def answer(signed: str) -> Said:
            if signed != f"Bearer for {name}":
                return 401, {"WWW-Authenticate": ask}, b"{}"
            return (307, {"Location": store}, b"") if kind == "blobs" else (200, {}, body)

        self.served[f"{repository}/{kind}/{digest}"] = answer
        return digest

    def _action(self, name: str) -> str:
        """Serve the repository ``acme/NAME`` of one commit, which is returned."""
        source = self._repositories.parent / name
        source.mkdir()
        (source / "action.yml").write_text(name, encoding="utf-8")
        commit_all(source)
        subprocess.run(["git", "clone", "--quiet", "--bare", source, self._published(name)],
                       check=True)
        return self.publish(name)

    def publish(self, name: str) -> str:
        """Serve the newest commit of the repository ``acme/NAME``'s source, and return it."""
        source = self._repositories.parent / name
        commit = subprocess.run(["git", "-C", source, "rev-parse", "HEAD"], check=True,
                                capture_output=True, text=True).stdout.strip()
        subprocess.run(["git", "-C", self._published(name), "fetch", "--quiet", source,
                        f"HEAD:{pinned_ref(commit)}"], check=True)
        return commit

    def _published(self, name: str) -> Path:
        """Where the repository ``acme/NAME`` is served from."""
        return self._repositories / "git" / "github.com" / "acme" / f"{name}.git"

    def real(self, text: str) -> str:
        """``text`` with each made-up digest and commit changed for the one it stands for."""
        for digit, sha256 in self.digests.items():
            text = text.replace(digit * 64, sha256)
        for digit, commit in self.commits.items():
            text = text.replace(digit * 40, commit)
        return text

    def pin(self, made_up: Pin) -> Pin:
        """The pin of ``made_up``'s input as it is served."""
        return Pin(made_up.kind, self.real(made_up.address), self.real(made_up.fingerprint))

    def pin_at(self, address: str) -> Pin:
        """The one pin whose address starts with ``address``."""
        pin, = (pin for pin in map(self.pin, SMALL_PINS) if pin.address.startswith(address))
        return pin


@pytest.fixture(name="site")
def _site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Site]:
    """The stand-in, as the one way the filler's program and git reach any site."""
    names = ",".join(f"DNS:{name}" for name in sorted(FILLER_SITES | {ELSEWHERE}))
    pem = tmp_path / "site.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
                    "ec_paramgen_curve:P-256", "-noenc", "-subj", "/CN=site", "-addext",
                    f"subjectAltName={names}", "-keyout", pem, "-out", tmp_path / "site.crt"],
                   check=True, capture_output=True)
    with pem.open("a", encoding="utf-8") as both:
        both.write((tmp_path / "site.crt").read_text(encoding="utf-8"))
    monkeypatch.setattr("server.TLS_PUBLISHERS", FILLER_SITES | {ELSEWHERE})
    monkeypatch.setattr("server._WAIT_SECONDS", 0)
    monkeypatch.setattr("web._PAUSE_SECONDS", 0)
    repositories = tmp_path / "publishers"
    (repositories / "maps").mkdir(parents=True)
    listening = socket.create_server(("127.0.0.1", 0))
    server = InputsServer(listening, Store(repositories), pem)
    server.RequestHandlerClass = Publishers
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{listening.getsockname()[1]}")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "site.crt"))
    monkeypatch.setenv("GIT_SSL_CAINFO", str(tmp_path / "site.crt"))
    yield Site(server, repositories)
    server.shutdown()
    thread.join()
    server.server_close()


class Filling:
    """A filler, the repository it follows and the store it fills."""

    def __init__(self, folder: Path, site: Site) -> None:
        """Follow a repository whose one branch holds SMALL, its digests those ``site`` serves."""
        self.site = site
        self.folder = folder
        self.gitea = folder / "gitea"
        self.store = folder / "store"
        (folder / "state").mkdir()
        self.push({path: site.real(text) for path, text in SMALL.items()})
        self.filler = self.started()

    def started(self) -> Filler:
        """A filler as its program starts one, on the same store and state."""
        state = self.folder / "state"
        return Filler(Branches(str(self.gitea), state / "repository.git"),
                      Stock(self.store, 10 ** 8), Wanted(state / "wanted.json"))

    def push(self, files: dict[str, str]) -> None:
        """Commit ``files`` to the branch checked out."""
        for name, text in files.items():
            (self.gitea / name).parent.mkdir(parents=True, exist_ok=True)
            (self.gitea / name).write_text(text, encoding="utf-8")
        commit_all(self.gitea)

    def git(self, *arguments: str) -> None:
        """Run git in the repository followed."""
        subprocess.run(["git", "-C", self.gitea, *arguments], check=True, capture_output=True)

    def held(self) -> list[Pin]:
        """SMALL's pins whose input the store holds."""
        stock = Stock(self.store, 0)
        return [pin for pin in map(self.site.pin, SMALL_PINS) if stock.holds(pin)]

    def age(self, pin: Pin, days: int) -> None:
        """Say that a branch last named ``pin`` that many days ago."""
        path = self.folder / "state" / "wanted.json"
        day = (datetime.now(UTC).date() - timedelta(days=days)).isoformat()
        rows = [[*row[:3], day if row[:3] == [pin.kind, pin.address, pin.fingerprint] else row[3]]
                for row in json.loads(path.read_text(encoding="utf-8"))]
        path.write_text(json.dumps(rows), encoding="utf-8")


@pytest.fixture(name="filling")
def _filling(tmp_path: Path, site: Site) -> Filling:
    """A filler that has made no pass yet."""
    return Filling(tmp_path, site)


class TestAPass:
    """What one pass puts in the store, and what it asks for to do so."""

    def test_every_input_is_stored_as_its_publisher_serves_it(self, filling: Filling) -> None:
        """Each address a job asks for, by the store's own reader, and the time of the pass."""
        before = time.time_ns()
        filling.filler.run_pass()
        assert filling.held() == list(map(filling.site.pin, SMALL_PINS))
        store = Store(filling.store)
        first = min(path.stat().st_mtime_ns for path in filling.store.glob("maps/*"))
        assert before <= store.passed() < first, "when the pass began, not when it ended"
        stored = {path.name: path.read_bytes() for path in filling.store.glob("files/*/*")}
        assert all(_hex(content) == name for name, content in stored.items())
        for address, content in ((COMPILED, b"compiled"), (TOOL, b"tool"), (WHEEL, b"the tool"),
                                 (f"{WHEEL}.metadata", b"its metadata"),
                                 (PYTHON, b"a whole Python")):
            assert store.file_for(address).path.read_bytes() == content
        page = store.file_for("https://pypi.org/simple/wheel/")
        assert page.content_type == "application/vnd.pypi.simple.v1+json"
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

    def test_a_token_goes_to_its_own_registry_alone(self, filling: Filling) -> None:
        """Not to the site it sends a layer's reader on to."""
        filling.filler.run_pass()
        signed = {address.split("/")[2] for address, token in filling.site.asked if token}
        assert signed == {"ghcr.io", "registry-1.docker.io"}
        assert any(address.startswith("https://production.") for address, _ in filling.site.asked)

    def test_the_next_pass_asks_for_nothing(self, filling: Filling) -> None:
        """Nor does a filler started anew: what is stored is known by the store alone."""
        filling.filler.run_pass()
        filling.site.asked.clear()
        filling.filler.run_pass()
        filling.started().run_pass()
        assert filling.site.asked == []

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


class TestWhatIsRefused:
    """An input that is not the one pinned, or not where the filler may look."""

    @staticmethod
    def _left_out(filling: Filling, capsys: pytest.CaptureFixture[str]) -> tuple[list[Pin], str]:
        """The pins a pass left out of the store, and what it logged of them."""
        filling.filler.run_pass()
        held = filling.held()
        said = "".join(line for line in capsys.readouterr().out.splitlines(keepends=True)
                       if line.startswith("not stored"))
        return [pin for pin in map(filling.site.pin, SMALL_PINS) if pin not in held], said

    @pytest.mark.parametrize("spoiled, pinned, why", [
        (COMPILED, COMPILED, "is not the file pinned"),
        (WHEEL, "https://pypi.org", "is not the file pinned"),
        (f"{WHEEL}.metadata", "https://pypi.org", "is not the file pinned"),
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
        assert not list(filling.store.glob(f"files/*/{_hex(b'another')}"))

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

    def test_the_real_uv_refuses_a_python_it_does_not_know(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The uv that installs every job, given a whole archive that is not Astral's."""
        uv = Path(shutil.which("uv") or "")
        listed = subprocess.run([uv, "python", "list", "3.14", "--only-downloads", "--no-config",
                                 "--output-format", "json"], check=True, capture_output=True)
        address = json.loads(listed.stdout)[0]["url"]
        filling.site.serve(address, _layer("python/bin/python3", b"not Astral's"))
        digest = filling.site.image("https://ghcr.io/v2/astral-sh/uv",
                                    _layer("uv", uv.read_bytes()))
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

    def test_a_commit_that_cannot_be_read_is_said_once_and_stops_nothing(
        self, filling: Filling, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """An old branch beside a sound one: the sound one's inputs are fetched all the same."""
        filling.git("switch", "--quiet", "--create", "old")
        filling.push({"forge/ci-inputs/tools.txt": "tool https://github.com/acme/tool\n"})
        filling.filler.run_pass()
        filling.filler.run_pass()
        assert capsys.readouterr().out.count("nothing is fetched for old (") == 1
        assert len(filling.held()) == len(SMALL_PINS)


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
        """One request a try, none in the next pass, and the store takes it once it is there."""
        monkeypatch.setattr("filler._RETRY_SECONDS", 2)
        filling.site.serve(COMPILED, b"", 404)
        filling.filler.run_pass()
        filling.filler.run_pass()
        assert [address for address, _ in filling.site.asked].count(COMPILED) == 1
        filling.site.serve(COMPILED, b"compiled")
        time.sleep(2)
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
        shared = [_hex(json.dumps({"for": "amd64"}).encode()), _hex(b"{}")]
        for pin, days in ((valkey, 30), (action, 30)):
            filling.age(pin, days)
        filling.age(filling.site.pin_at(COMPILED), 1)  # Named again today: the store is tidied.
        filling.started().run_pass()
        assert len(filling.held()) == len(SMALL_PINS)
        layer = _hex(_layer("valkey", b"valkey"))
        assert list(filling.store.glob(f"files/*/{layer}"))

        for pin in (valkey, action):
            filling.age(pin, 31)
        filling.age(filling.site.pin_at(COMPILED), 1)
        filling.started().run_pass()
        assert [pin for pin in map(filling.site.pin, SMALL_PINS) if pin not in filling.held()] == [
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
        for limit, dropped in ((size - 1, [valkey]), (0, [action, valkey])):
            monkeypatch.setattr("filler._SIZE_LIMIT", limit)
            filling.age(filling.site.pin_at(COMPILED), 1)
            filling.started().run_pass()
            held = filling.held()
            assert [pin for pin in map(filling.site.pin, SMALL_PINS) if pin not in held] == dropped
            assert filling.site.asked == []

    def test_an_action_moved_to_a_new_commit_drops_the_old_one(self, filling: Filling) -> None:
        """Its repository stays for the new commit, and still serves it whole."""
        filling.filler.run_pass()
        source = filling.site.real("1" * 40)
        repository = filling.store / "git" / "github.com" / "acme" / "first.git"
        (filling.folder / "first" / "action.yml").write_text("moved", encoding="utf-8")
        commit_all(filling.folder / "first")
        moved = filling.site.publish("first")
        filling.push({path: filling.site.real(SMALL[path]).replace(source, moved) for path in
                      (".github/workflows/ci.yml", ".github/actions/ours/action.yml")})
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
        filler = Filler(Branches(str(filling.gitea), state / "repository.git"),
                        Stock(filling.store, 20), Wanted(state / "wanted.json"))
        filler.run_pass()
        assert "longer than the" in capsys.readouterr().out
        assert Store(filling.store).passed() > 0
        assert sum(path.stat().st_size for path in filling.store.glob("files/*/*")) <= 20
