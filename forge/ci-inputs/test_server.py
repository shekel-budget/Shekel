"""The server of CI's inputs, driven by the clients CI's jobs run: uv, git and openssl's TLS.

Each test stores its own small inputs, starts the server on a free port of 127.0.0.1 and asks it
as a job machine would: as an HTTP proxy, trusting only the certificate ``certificate.sh`` made.
No test reaches the internet, and the proxy is each client's only way out.
"""

import gzip
import hashlib
import http.client
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import tomllib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pytest

from filler import run_pass
from publishers import PLAIN_PUBLISHERS, TLS_PUBLISHERS
from server import _GITS_AT_ONCE, _MAX_HEADERS, InputsServer
from stand_in import (
    WHEEL,
    WHEEL_PAGE,
    Filling,
    layer_of,
    metadata_of,
    sha256_of,
    tool_of,
    wheel_of,
)
from store import GIT_ENVIRONMENT, Store, pinned_ref
from test_pins import PYPI, ROOT

HERE = Path(__file__).resolve().parent
WHEEL_NAME = "demo-1.0-py3-none-any.whl"
WHEEL_ADDRESS = f"https://files.pythonhosted.org/packages/aa/bb/{WHEEL_NAME}"
INDEX_ADDRESS = "https://pypi.org/simple/demo/"


@dataclass
class Inputs:
    """A running server: its store, its port and the authority that vouches for it."""

    store: Path
    port: int
    authority: Path

    @property
    def proxy(self) -> str:
        """The server's address, as a client's proxy setting names it."""
        return f"http://127.0.0.1:{self.port}"

    def add(self, address: str, content: bytes, content_type: str, name: str = "test") -> str:
        """Store ``content`` for ``address`` in the map ``name``, and return its sha256."""
        sha256 = hashlib.sha256(content).hexdigest()
        file = self.store / "files" / sha256[:2] / sha256
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)
        self.write_map(name, {address: {"sha256": sha256, "type": content_type}}, keep=True)
        return sha256

    def write_map(self, name: str, entries: dict[str, dict[str, str]], keep: bool) -> None:
        """Replace the map ``name`` by a rename, with ``entries`` beside its old ones or alone."""
        path = self.store / "maps" / f"{name}.json"
        if keep and path.exists():
            entries = json.loads(path.read_text(encoding="utf-8")) | entries
        new = path.with_suffix(".new")
        new.write_text(json.dumps(entries), encoding="utf-8")
        new.rename(path)

    def pass_began(self, seconds_from_now: float) -> None:
        """Say that the filler's last finished pass began then."""
        (self.store / "passed").touch()
        began = time.time() + seconds_from_now
        os.utime(self.store / "passed", (began, began))

    def site(self, host: str) -> http.client.HTTPSConnection:
        """A connection to ``host`` by way of the server, trusting its authority alone."""
        trust = ssl.create_default_context(cafile=str(self.authority))
        connection = http.client.HTTPSConnection("127.0.0.1", self.port, context=trust, timeout=20)
        connection.set_tunnel(host, 443)
        return connection

    def say(self, sent: bytes) -> socket.socket:
        """A plain connection on which ``sent`` was sent, byte for byte."""
        connection = socket.create_connection(("127.0.0.1", self.port), timeout=20)
        connection.sendall(sent)
        return connection

    def get(self, host: str, path: str, method: str = "GET") -> tuple[int, dict[str, str], bytes]:
        """Ask ``https://HOST/PATH``: the status, the headers and the body."""
        connection = self.site(host)
        connection.request(method, path)
        answer = connection.getresponse()
        headers = {name.lower(): value for name, value in answer.getheaders()}
        body = answer.read()
        connection.close()
        return answer.status, headers, body


@pytest.fixture(name="authority", scope="session")
def _authority(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The folder ``certificate.sh`` makes: the authority's certificate and the server's PEM."""
    folder = tmp_path_factory.mktemp("certificate") / "made"
    subprocess.run([HERE / "certificate.sh", folder], check=True, capture_output=True)
    return folder


@pytest.fixture(name="inputs")
def _inputs(tmp_path: Path, authority: Path) -> Iterator[Inputs]:
    """An empty store and a server answering from it until the test ends.

    The filler's last pass began an hour from now, so nothing asked for here is waited for.
    """
    store = tmp_path / "store"
    (store / "maps").mkdir(parents=True, exist_ok=True)
    listening = socket.create_server(("127.0.0.1", 0))
    server = InputsServer(listening, Store(store), authority / "server.pem")
    thread = threading.Thread(target=server.serve_forever, args=[0.01])
    thread.start()
    running = Inputs(store, listening.getsockname()[1], authority / "ca.crt")
    running.pass_began(3600)
    yield running
    server.shutdown()
    thread.join()
    server.server_close()


def _wheel(greeting: str = "hello") -> bytes:
    """A valid wheel of the package ``demo`` 1.0, whose one module holds ``greeting``."""
    return wheel_of("demo", "1.0", {"demo.py": f"GREETING = {greeting!r}\n"})


class TestAddresses:
    """What an address is answered with, and which are refused."""

    def test_a_stored_file_is_served_at_its_publishers_address(self, inputs: Inputs) -> None:
        """The bytes, their length and type, under the address exactly as the client spells it."""
        inputs.add("https://releases.astral.sh/a%2Bb.tar.gz", b"python", "application/gzip")
        status, headers, body = inputs.get("releases.astral.sh", "/a%2Bb.tar.gz")
        assert (status, body) == (200, b"python")
        assert headers["content-type"] == "application/gzip"
        assert headers["content-length"] == "6"
        assert "docker-content-digest" not in headers

    def test_an_address_not_stored_is_refused_and_logged(
        self, inputs: Inputs, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """404, and a line naming the address: what step#4458's proof reads for "no miss"."""
        status, _, body = inputs.get("pypi.org", "/simple/unknown/")
        assert (status, body) == (404, b"not stored: https://pypi.org/simple/unknown/\n")
        logged = capsys.readouterr().out
        assert "refused (not stored) GET https://pypi.org/simple/unknown/\n" in logged

    def test_a_site_no_input_comes_from_is_refused(self, inputs: Inputs) -> None:
        """A CONNECT to any other name, or to a publisher's other port, opens nothing."""
        for authority in ("example.com:443", "github.com:22", "github.com", "127.0.0.1:443"):
            with socket.create_connection(("127.0.0.1", inputs.port), timeout=20) as client:
                client.sendall(f"CONNECT {authority} HTTP/1.1\r\n\r\n".encode())
                assert client.makefile("rb").readline() == b"HTTP/1.1 403 Forbidden\r\n"

    def test_the_actions_archive_site_connects_and_holds_nothing(self, inputs: Inputs) -> None:
        """Not found, not refused at the connection: the runner then fetches by git at once."""
        assert inputs.get("codeload.github.com", "/actions/checkout/tar.gz/abc")[0] == 404

    def test_plain_http_is_for_debian_alone(self, inputs: Inputs) -> None:
        """apt's address is answered over plain HTTP; a TLS publisher's never is."""
        inputs.add("http://deb.debian.org/debian/dists/trixie/InRelease", b"signed", "text/plain")
        inputs.add("https://pypi.org/simple/demo/", b"index", "text/html")
        found = {}
        for address in ("http://deb.debian.org/debian/dists/trixie/InRelease",
                        "http://pypi.org/simple/demo/", "https://pypi.org/simple/demo/",
                        "/debian/dists/trixie/InRelease"):
            connection = http.client.HTTPConnection("127.0.0.1", inputs.port, timeout=20)
            connection.request("GET", address)
            found[address] = connection.getresponse().status
            connection.close()
        assert list(found.values()) == [200, 403, 403, 403], found

    def test_an_address_that_is_none_is_refused_and_logged(
        self, inputs: Inputs, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Python's own reader of addresses raises over it."""
        with inputs.say(b"GET http://[x HTTP/1.1\r\n\r\n") as connection:
            assert connection.recv(100).startswith(b"HTTP/1.1 403 ")
        assert capsys.readouterr().out.startswith("refused (not a publisher of CI's inputs) GET ")

    def test_a_refusal_ends_the_connection(self, inputs: Inputs) -> None:
        """A refused request's body is left unread, and is never taken for the next request."""
        with inputs.say(b"POST http://deb.debian.org/a HTTP/1.1\r\nContent-Length: 40\r\n\r\n"
                        b"GET http://deb.debian.org/b HTTP/1.1\r\n\r\n") as connection:
            answer = connection.makefile("rb").read()
        assert answer.count(b"HTTP/1.1 ") == 1 and b"\r\nConnection: close\r\n" in answer

    @pytest.mark.parametrize("over, status", [(0, b"404"), (1, b"431")])
    def test_headers_longer_than_their_limit_are_refused(
        self, inputs: Inputs, over: int, status: bytes,
    ) -> None:
        """Two, neither of them as long as one alone may be; at the limit they are read."""
        first = b"A: " + b"x" * 40_000 + b"\r\n"
        last = b"B: " + b"x" * (_MAX_HEADERS + over - len(first) - 7) + b"\r\n\r\n"
        assert len(first + last) == _MAX_HEADERS + over
        with inputs.say(b"GET http://deb.debian.org/a HTTP/1.1\r\n" + first + last) as connection:
            assert connection.recv(100).startswith(b"HTTP/1.1 " + status)

    def test_an_image_is_told_its_digest(self, inputs: Inputs) -> None:
        """A registry's clients read a manifest's digest from a header, by HEAD and by GET."""
        path = "/v2/astral-sh/uv/manifests/sha256:0"
        kind = "application/vnd.oci.image.index.v1+json"
        sha256 = inputs.add(f"https://ghcr.io{path}", b"{}", kind)
        for method, content in (("HEAD", b""), ("GET", b"{}")):
            status, headers, body = inputs.get("ghcr.io", path, method)
            assert (status, body) == (200, content)
            assert headers["docker-content-digest"] == f"sha256:{sha256}"
            assert (headers["content-type"], headers["content-length"]) == (kind, "2")

    def test_many_requests_share_one_connection(self, inputs: Inputs) -> None:
        """uv asks for file after file on a connection it opened once."""
        inputs.add("https://files.pythonhosted.org/one", b"1", "text/plain")
        inputs.add("https://files.pythonhosted.org/two", b"22", "text/plain")
        connection = inputs.site("files.pythonhosted.org")
        bodies = []
        for path in ("/one", "/two", "/one"):
            connection.request("GET", path)
            bodies.append(connection.getresponse().read())
        connection.close()
        assert bodies == [b"1", b"22", b"1"]

    def test_nothing_is_written(self, inputs: Inputs) -> None:
        """An upload is refused, to a package index as to a registry."""
        for host, path in (("pypi.org", "/legacy/"), ("ghcr.io", "/v2/a/b/blobs/uploads/")):
            assert inputs.get(host, path, "POST")[0] == 403
        assert inputs.get("pypi.org", "/legacy/", "PUT")[0] == 501

    def test_a_jobs_odd_characters_are_escaped_in_the_log(
        self, inputs: Inputs, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A job cannot write a line of its own choosing, or a terminal's control codes."""
        with socket.create_connection(("127.0.0.1", inputs.port), timeout=20) as client:
            client.sendall(b"GET http://x/\x1b[31m\xe9 HTTP/1.1\r\n\r\n")
            assert client.makefile("rb").readline() == b"HTTP/1.1 403 Forbidden\r\n"
        assert "http://x/\\x1b[31m\\xe9\n" in capsys.readouterr().out


class TestMaps:
    """The filler's changes to the maps, taken up while the server runs."""

    def test_a_map_added_replaced_and_deleted_is_taken_up(self, inputs: Inputs) -> None:
        """Each change answers the next request: no restart, and no half of a replaced map."""
        first = {"https://pypi.org/a": {"sha256": inputs.add("https://pypi.org/b", b"b", "text/b"),
                                        "type": "text/a"}}
        assert inputs.get("pypi.org", "/a")[0] == 404
        inputs.write_map("more", first, keep=False)
        assert inputs.get("pypi.org", "/a")[0] == 200
        inputs.write_map("more", {}, keep=False)
        assert inputs.get("pypi.org", "/a")[0] == 404
        (inputs.store / "maps" / "test.json").unlink()
        assert inputs.get("pypi.org", "/b")[0] == 404

    def test_of_two_maps_naming_an_address_the_newer_answers(self, inputs: Inputs) -> None:
        """Whatever their names: PyPI's newest page lists every file an older one did."""
        address = "https://pypi.org/simple/demo/"
        for name, page in (("b", b"older"), ("a", b"newer")):
            inputs.add(address, page, "text/html", name)
        assert inputs.get("pypi.org", "/simple/demo/")[2] == b"newer"

    def test_maps_that_cannot_be_listed_are_a_fault_and_not_an_empty_store(
        self, tmp_path: Path,
    ) -> None:
        """A server out of files once told 91 of 600 clients a stored file was not stored."""
        (tmp_path / "maps").write_text("no folder", encoding="utf-8")
        with pytest.raises(NotADirectoryError):
            Store(tmp_path).file_for("https://pypi.org/a")

    def test_a_map_deleted_while_the_maps_are_read_costs_no_other(
        self, inputs: Inputs, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The filler deletes one between the server's listing of them and its reading of them."""
        inputs.add(f"{INDEX_ADDRESS}kept", b"kept", "text/plain", "kept")
        inputs.add(f"{INDEX_ADDRESS}gone", b"gone", "text/plain", "gone")
        listed = vars(Store)["_maps_on_disk"]

        def then_one_goes(store: Store) -> dict[str, tuple[int, int]]:
            """The maps listed, one of them deleted since."""
            found = listed(store)
            (inputs.store / "maps" / "gone.json").unlink(missing_ok=True)
            return found

        monkeypatch.setattr("store.Store._maps_on_disk", then_one_goes)
        assert inputs.get("pypi.org", "/simple/demo/kept")[::2] == (200, b"kept")
        assert inputs.get("pypi.org", "/simple/demo/gone")[0] == 404

    def test_a_map_cannot_name_a_path(self, tmp_path: Path) -> None:
        """What a map names becomes a path only when it is a sha256."""
        (tmp_path / "maps").mkdir()
        entry = {"sha256": "../../etc/passwd", "type": "text/plain"}
        (tmp_path / "maps" / "bad.json").write_text(json.dumps({"https://pypi.org/a": entry}))
        with pytest.raises(ValueError, match="is no sha256"):
            Store(tmp_path).file_for("https://pypi.org/a")


class TestWaiting:
    """A job that asks before the filler has looked at its commit."""

    ADDRESS = "https://pypi.org/late"

    def test_a_file_stored_while_it_is_waited_for_is_served(self, inputs: Inputs) -> None:
        """The answer comes with the file, and not with the end of the filler's pass."""
        inputs.pass_began(-3600)
        late = threading.Timer(1, inputs.add, (self.ADDRESS, b"here", "text/plain"))
        late.start()
        assert inputs.get("pypi.org", "/late")[::2] == (200, b"here")
        late.join()

    def test_a_pass_begun_before_the_request_does_not_end_the_wait(self, inputs: Inputs) -> None:
        """It may have looked before the commit was pushed; one begun after it has looked."""
        inputs.pass_began(-3600)
        earlier = threading.Timer(0.5, inputs.pass_began, (-5,))
        later = threading.Timer(2, inputs.pass_began, (0,))
        asked = time.monotonic()
        earlier.start()
        later.start()
        assert inputs.get("pypi.org", "/late")[0] == 404
        assert 2 <= time.monotonic() - asked < 10
        later.join()

    def test_a_filler_that_never_ran_is_waited_for_no_longer_than_the_limit(
        self, inputs: Inputs, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The store then holds no time of a pass at all."""
        monkeypatch.setattr("server._WAIT_SECONDS", 1)
        (inputs.store / "passed").unlink()
        assert inputs.get("pypi.org", "/late")[0] == 404

    @pytest.mark.parametrize("host", ["deb.debian.org", "pypi.org"], ids=["plain", "TLS"])
    def test_a_client_that_hangs_up_is_waited_for_no_longer(
        self, inputs: Inputs, capsys: pytest.CaptureFixture[str], host: str,
    ) -> None:
        """Its thread ends in a moment, and not with the wait: the network counts it no more."""
        inputs.pass_began(-3600)
        before = threading.active_count()
        if host == "pypi.org":
            connection = inputs.site(host)
            connection.request("GET", "/late")
        else:
            connection = inputs.say(b"GET http://deb.debian.org/late HTTP/1.1\r\n\r\n")
        time.sleep(1.5)
        assert threading.active_count() == before + 1, "it waits while its client does"
        connection.close()
        latest = time.monotonic() + 5
        while threading.active_count() > before and time.monotonic() < latest:
            time.sleep(0.05)
        assert threading.active_count() == before
        said = capsys.readouterr().out
        assert f"the client left while http{'s' * (host == 'pypi.org')}://{host}/late " in said
        assert "refused" not in said

    def test_an_actions_archive_is_not_waited_for(self, inputs: Inputs) -> None:
        """None is ever stored, and the runner asks for one before each action's git fetch."""
        inputs.pass_began(-3600)
        asked = time.monotonic()
        assert inputs.get("codeload.github.com", "/actions/checkout/tar.gz/abc")[0] == 404
        assert time.monotonic() - asked < 2


class TestUv:
    """``uv sync --locked`` by the server, the lock naming the publishers' addresses."""

    @staticmethod
    def _uv(inputs: Inputs, project: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
        """Run uv in ``project`` with its proxy and trust set as a job machine's will be."""
        home = project.parent / "home"
        (home / "uv").mkdir(parents=True, exist_ok=True)
        (home / "uv" / "uv.toml").write_text(
            f'https-proxy = "{inputs.proxy}"\nsystem-certs = true\n', encoding="utf-8",
        )
        uv = shutil.which("uv")
        assert uv is not None, "the lock's own uv installs every job, so it is on PATH"
        return subprocess.run(
            [uv, *arguments, "--python", sys.executable], cwd=project, check=False,
            capture_output=True, text=True, timeout=60,
            env={"PATH": os.environ["PATH"], "HOME": str(home), "XDG_CONFIG_HOME": str(home),
                 "UV_CACHE_DIR": str(home / "cache"), "UV_PYTHON_DOWNLOADS": "never",
                 "UV_HTTP_RETRIES": "0", "SSL_CERT_FILE": str(inputs.authority)},
        )

    def _locked_project(self, inputs: Inputs, tmp_path: Path) -> Path:
        """A project whose lock names ``demo``'s wheel at PyPI's address, the wheel stored."""
        sha256 = inputs.add(WHEEL_ADDRESS, _wheel(), "application/octet-stream")
        index = {"meta": {"api-version": "1.0"}, "name": "demo", "files": [
            {"filename": WHEEL_NAME, "url": WHEEL_ADDRESS, "hashes": {"sha256": sha256}}]}
        inputs.add(INDEX_ADDRESS, json.dumps(index).encode(),
                   "application/vnd.pypi.simple.v1+json")
        project = tmp_path / "project"
        project.mkdir()
        (project / "pyproject.toml").write_text(
            '[project]\nname = "app"\nversion = "1"\nrequires-python = ">=3.14"\n'
            'dependencies = ["demo"]\n[tool.uv]\npackage = false\n', encoding="utf-8",
        )
        locked = self._uv(inputs, project, "lock")
        assert locked.returncode == 0, locked.stderr
        assert WHEEL_ADDRESS in (project / "uv.lock").read_text(encoding="utf-8")
        shutil.rmtree(tmp_path / "home")
        return project

    def test_a_locked_sync_installs_from_the_store(self, inputs: Inputs, tmp_path: Path) -> None:
        """The lock is unchanged, and the package it names is installed."""
        project = self._locked_project(inputs, tmp_path)
        before = (project / "uv.lock").read_bytes()
        synced = self._uv(inputs, project, "sync", "--locked")
        assert synced.returncode == 0, synced.stderr
        assert (project / "uv.lock").read_bytes() == before
        assert len(list(project.glob(".venv/lib/python*/site-packages/demo.py"))) == 1

    def test_uv_refuses_another_wheel_at_the_address(self, inputs: Inputs, tmp_path: Path) -> None:
        """The job trusts the lock's sha256, not the server."""
        project = self._locked_project(inputs, tmp_path)
        inputs.add(WHEEL_ADDRESS, _wheel("tampered"), "application/octet-stream")
        synced = self._uv(inputs, project, "sync", "--locked")
        assert synced.returncode != 0
        assert "Hash mismatch" in synced.stderr

    def _project_of_a_source(self, inputs: Inputs, filling: Filling, tmp_path: Path) -> Path:
        """A project under this repository's own rules for uv, whose one package uv must build by
        the tool ``wheel``, and a store the filler filled for its lock.
        """
        rules = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["uv"]
        project = tmp_path / "project"
        project.mkdir()
        (project / "pyproject.toml").write_text(
            '[project]\nname = "app"\nversion = "1"\nrequires-python = ">=3.14"\n'
            'dependencies = ["demo"]\n[tool.uv]\npackage = false\n'
            f'exclude-newer = {json.dumps(rules["exclude-newer"])}\n'
            f'require-build-hashes = {json.dumps(rules["require-build-hashes"])}\n'
            '[[tool.uv.build-constraint-dependencies]]\nrequirement = "wheel==1"\n'
            f'hashes = ["sha256:{filling.site.digests["1"]}"]\n', encoding="utf-8",
        )
        source = layer_of({f"demo-1.0/{name}": content for name, content in {
            "PKG-INFO": metadata_of("demo", "1.0").encode(), WHEEL_NAME: _wheel(),
            "pyproject.toml": b'[project]\nname = "demo"\nversion = "1.0"\n[build-system]\n'
                              b'requires = ["wheel"]\nbuild-backend = "wheel_backend"\n',
        }.items()})
        address = f"{PYPI}/demo-1.0.tar.gz"
        filling.site.serve(address, source)
        inputs.add(address, source, "application/octet-stream")
        inputs.add(INDEX_ADDRESS, json.dumps({
            "meta": {"api-version": "1.0"}, "name": "demo", "files": [
                {"filename": "demo-1.0.tar.gz", "url": address,
                 "hashes": {"sha256": sha256_of(source)}, "upload-time": "2026-01-01T00:00:00Z"}],
        }).encode(), "application/vnd.pypi.simple.v1+json")
        locked = self._uv(inputs, project, "lock")
        assert locked.returncode == 0, locked.stderr
        shutil.rmtree(tmp_path / "home")
        (inputs.store / "maps" / "test.json").unlink()
        filling.push({"uv.lock": (project / "uv.lock").read_text(encoding="utf-8")})
        run_pass(filling.filler)
        return project

    def test_a_source_is_built_by_the_tool_on_the_fillers_page(
        self, inputs: Inputs, filling: Filling, tmp_path: Path,
    ) -> None:
        """The filler's own page, metadata and all, is one uv takes a build tool from."""
        project = self._project_of_a_source(inputs, filling, tmp_path)
        synced = self._uv(inputs, project, "sync", "--locked")
        assert synced.returncode == 0, synced.stderr
        assert len(list(project.glob(".venv/lib/python*/site-packages/demo.py"))) == 1

    @pytest.mark.parametrize("altered", ["the wheel", "the wheel and the page", "the metadata"])
    def test_uv_refuses_an_altered_build_tool(
        self, inputs: Inputs, filling: Filling, tmp_path: Path, altered: str,
    ) -> None:
        """By the pin it is held by, whatever the page says, and the metadata by the page."""
        project = self._project_of_a_source(inputs, filling, tmp_path)
        page = Store(inputs.store).file_for(WHEEL_PAGE).path.read_bytes()
        kind = "application/octet-stream"
        if altered == "the metadata":
            inputs.add(f"{WHEEL}.metadata", metadata_of("wheel", "1").encode() + b"\n", kind)
        else:
            another = inputs.add(WHEEL, tool_of("1") + b"\0", kind)
            if altered != "the wheel":
                inputs.add(WHEEL_PAGE, page.replace(filling.site.digests["1"].encode(),
                                                    another.encode()),
                           "application/vnd.pypi.simple.v1+json")
        synced = self._uv(inputs, project, "sync", "--locked")
        assert synced.returncode != 0
        assert "Hash mismatch" in synced.stderr, synced.stderr


class TestGit:
    """An action's commit, fetched by git as Gitea's runner fetches one."""

    @staticmethod
    def _git(*arguments: str | Path, cwd: Path, check: bool = True) -> str:
        """Run git with no settings but its arguments', and return what it printed."""
        return subprocess.run(
            ["git", *arguments], cwd=cwd, check=check, capture_output=True, text=True, timeout=60,
            env={"PATH": os.environ["PATH"], "HOME": str(cwd), "GIT_CONFIG_NOSYSTEM": "1",
                 "GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b",
                 "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@b"},
        ).stdout.strip()

    def _stored_action(self, inputs: Inputs, tmp_path: Path) -> str:
        """Store a repository ``acme/action`` pinned at the first of its two commits; its id."""
        source = tmp_path / "source"
        source.mkdir()
        self._git("init", "--quiet", cwd=source)
        for text in ("pinned", "newer"):
            (source / "action.yml").write_text(text, encoding="utf-8")
            self._git("add", "action.yml", cwd=source)
            self._git("commit", "--quiet", "--message", text, cwd=source)
        bare = inputs.store / "git" / "github.com" / "acme" / "action.git"
        self._git("clone", "--quiet", "--bare", source, bare, cwd=source)
        commit = self._git("rev-parse", "HEAD~1", cwd=source)
        self._git("update-ref", pinned_ref(commit), commit, cwd=bare)
        return commit

    def _fetch(self, inputs: Inputs, clone: Path, url: str, commit: str, check: bool) -> None:
        """Fetch ``commit`` alone, with the arguments of the runner's own fetch (git.go:361)."""
        clone.mkdir()
        self._git("init", "--quiet", cwd=clone)
        self._git("remote", "add", "origin", url, cwd=clone)
        self._git("-c", f"http.proxy={inputs.proxy}", "-c", f"http.sslCAInfo={inputs.authority}",
                  "fetch", "--depth", "1", "--no-tags", "--", "origin",
                  f"+{commit}:refs/pinned/{commit}", cwd=clone, check=check)

    @pytest.mark.parametrize("url", ["https://github.com/acme/action",
                                     "https://github.com/acme/action.git"])
    def test_a_pinned_commit_is_fetched(self, inputs: Inputs, tmp_path: Path, url: str) -> None:
        """The commit a workflow pins, not the newest, by either spelling of the address."""
        commit = self._stored_action(inputs, tmp_path)
        clone = tmp_path / "clone"
        self._fetch(inputs, clone, url, commit, check=True)
        assert self._git("show", f"{commit}:action.yml", cwd=clone) == "pinned"

    def test_a_repository_not_stored_is_refused(
        self, inputs: Inputs, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Nothing is fetched for it, and the log names it."""
        self._fetch(inputs, tmp_path / "clone", "https://github.com/acme/other", "a" * 40,
                    check=False)
        assert not list((tmp_path / "clone" / ".git" / "refs").rglob("a" * 40))
        assert ("refused (no such repository or commit stored) GET "
                "https://github.com/acme/other/info/refs" in capsys.readouterr().out)

    def test_a_commit_not_pinned_is_waited_for_then_refused(
        self, inputs: Inputs, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """An action moved to a new commit is stored already, at the old one alone."""
        self._stored_action(inputs, tmp_path)
        newer = self._git("rev-parse", "HEAD", cwd=tmp_path / "source")
        bare = inputs.store / "git" / "github.com" / "acme" / "action.git"
        url = "https://github.com/acme/action"
        self._fetch(inputs, tmp_path / "refused", url, newer, check=False)
        assert ("refused (no such repository or commit stored) POST "
                f"{url}/git-upload-pack" in capsys.readouterr().out)
        inputs.pass_began(-3600)
        pinned = threading.Timer(
            1, self._git, ("update-ref", pinned_ref(newer), newer), {"cwd": bare})
        pinned.start()
        self._fetch(inputs, tmp_path / "waited", url, newer, check=True)
        pinned.join()

    def test_a_list_of_the_refs_waits_for_a_pass_begun_after_it(
        self, inputs: Inputs, tmp_path: Path,
    ) -> None:
        """The landing check asks for a release's tag so (``tools/quill/_versions.py``): the
        repository is stored already, at the commit pinned before, and the new release's tag is
        not.  A fetch of a commit that is stored waits for nothing.
        """
        commit = self._stored_action(inputs, tmp_path)
        bare = inputs.store / "git" / "github.com" / "acme" / "action.git"
        url = "https://github.com/acme/action"
        inputs.pass_began(-3600)
        began = time.monotonic()
        self._fetch(inputs, tmp_path / "clone", url, commit, check=True)
        assert time.monotonic() - began < 1
        tagged = threading.Timer(
            1, self._git, ("update-ref", "refs/tags/v1.0.0", commit), {"cwd": bare})
        finished = threading.Timer(2, inputs.pass_began, (0,))
        tagged.start()
        finished.start()
        listed = self._git("-c", f"http.proxy={inputs.proxy}", "-c",
                           f"http.sslCAInfo={inputs.authority}", "ls-remote", url,
                           "refs/tags/v1.0.0", "refs/tags/v1.0.0^{}", cwd=tmp_path)
        finished.join()
        assert listed == f"{commit}\trefs/tags/v1.0.0"

    def test_a_repository_of_another_account_is_served(
        self, inputs: Inputs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The filler's account owns the store, and git tells another's of it only if told to."""
        commit = self._stored_action(inputs, tmp_path)
        bare = inputs.store / "git" / "github.com" / "acme" / "action.git"
        monkeypatch.setitem(GIT_ENVIRONMENT, "GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")
        untold = subprocess.run(["git", "-C", bare, "show-ref"], env=GIT_ENVIRONMENT, check=False,
                                capture_output=True, text=True)
        assert "dubious ownership" in untold.stderr, "the case is not the one it names"
        self._fetch(inputs, tmp_path / "clone", "https://github.com/acme/action", commit, True)

    def test_so_many_gits_run_at_once_and_no_more(
        self, inputs: Inputs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Three times as many fetches are all answered, the ones past the limit in their turn."""
        self._stored_action(inputs, tmp_path)
        run, counting = subprocess.run, threading.Lock()
        running = most = 0

        def counted(
            *arguments: object, check: bool, **settings: object,
        ) -> subprocess.CompletedProcess:
            nonlocal running, most
            with counting:
                running += 1
                most = max(most, running)
            time.sleep(0.05)
            with counting:
                running -= 1
            return run(*arguments, check=check, **settings)

        monkeypatch.setattr("server.subprocess.run", counted)
        asked = 3 * _GITS_AT_ONCE
        with ThreadPoolExecutor(asked) as clients:
            answers = list(clients.map(lambda _: inputs.get(
                "github.com", "/acme/action/info/refs?service=git-upload-pack"), range(asked)))
        assert [status for status, _, _ in answers] == [200] * asked
        assert 1 < most <= _GITS_AT_ONCE

    def test_a_push_is_refused(self, inputs: Inputs, tmp_path: Path) -> None:
        """The refs a push asks for are no file and no fetch; the push itself is no fetch."""
        self._stored_action(inputs, tmp_path)
        refs = "/acme/action/info/refs?service=git-receive-pack"
        assert inputs.get("github.com", refs)[0] == 404
        assert inputs.get("github.com", "/acme/action/git-receive-pack", "POST")[0] == 403

    def test_a_repository_path_cannot_leave_the_store(self, inputs: Inputs) -> None:
        """No part of an address climbs out of its site's folder, where a repository waits."""
        subprocess.run(["git", "init", "--quiet", "--bare", inputs.store / "git" / "outside.git"],
                       check=True)
        (inputs.store / "git" / "github.com").mkdir()
        for path in ("/../outside/git-upload-pack", "/acme/../../outside/git-upload-pack",
                     "/./../outside/git-upload-pack", "/acme/git-upload-pack",
                     "//git-upload-pack"):
            connection = inputs.site("github.com")
            connection.request("POST", path, body=b"0000")
            assert connection.getresponse().status == 404, path
            connection.close()

    @pytest.mark.parametrize("headers, body, why", [
        ({"Content-Length": "70000"}, b"", "a body of 70000 bytes"),
        ({"Content-Length": "x"}, b"", "a body of no length"),
        ({"Transfer-Encoding": "chunked"}, b"zz\r\n", "a body of no length"),
        ({"Transfer-Encoding": "chunked"}, b"fffff\r\n", "a body of 1048575 bytes"),
        ({"Content-Encoding": "gzip", "Content-Length": "4"}, b"junk", "does not unpack"),
        ({"Content-Encoding": "gzip"}, gzip.compress(bytes(100_000)), "cut short, or too long"),
    ])
    def test_a_malformed_fetch_is_refused(
        self, inputs: Inputs, headers: dict[str, str], body: bytes, why: str,
    ) -> None:
        """A body too long or not as it says is read no further, gzip's growth included."""
        if "Transfer-Encoding" not in headers:
            headers = {"Content-Length": str(len(body))} | headers
        connection = inputs.site("github.com")
        connection.putrequest("POST", "/acme/action/git-upload-pack")
        for name, value in headers.items():
            connection.putheader(name, value)
        connection.endheaders()
        connection.send(body)
        answer = connection.getresponse()
        assert (answer.status, why in answer.read().decode()) == (400, True)
        connection.close()


class TestStart:
    """How its unit starts it: handed the one socket it listens on, and refused any other."""

    def test_it_opens_no_socket_of_its_own(
        self, tmp_path: Path, authority: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The unit refuses the process an internet socket, so one opened here is no start."""
        opened = []

        class Recorded(socket.socket):
            """A socket that records each one made anew, not handed over by its number."""

            def __init__(self, family: int = -1, kind: int = -1, proto: int = -1,
                         fileno: int | None = None) -> None:
                if fileno is None:
                    opened.append(family)
                super().__init__(family, kind, proto, fileno)

        with socket.create_server(("127.0.0.1", 0)) as listening:
            monkeypatch.setattr(socket, "socket", Recorded)
            InputsServer(listening, Store(tmp_path), authority / "server.pem")
        assert not opened

    def test_it_serves_on_the_socket_it_is_handed(self, tmp_path: Path, authority: Path) -> None:
        """Started as systemd starts it (sd_listen_fds(3)), it answers on that socket."""
        (tmp_path / "maps").mkdir()
        with socket.create_server(("127.0.0.1", 0)) as listening:
            port = listening.getsockname()[1]
            asked = Inputs(tmp_path, port, authority / "ca.crt")
            asked.pass_began(3600)
            command = (f'exec 3<&{listening.fileno()}; LISTEN_PID=$$ LISTEN_FDS=1 '
                       'exec "$0" -EsB "$@"')
            with subprocess.Popen(
                ["bash", "-c", command, sys.executable, HERE / "server.py", tmp_path,
                 authority / "server.pem"], pass_fds=[listening.fileno()],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            ) as server:
                try:
                    status, _, _ = asked.get("pypi.org", "/")
                finally:
                    server.terminate()
                assert (status, server.stdout.read()) == (
                    404, "refused (not stored) GET https://pypi.org/\n")

    def test_it_refuses_to_start_without_that_socket(self, authority: Path) -> None:
        """Run by hand it says why, and listens on nothing."""
        ran = subprocess.run(
            [sys.executable, "-EsB", HERE / "server.py", "/nowhere", authority / "server.pem"],
            check=False, capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin"},
        )
        assert (ran.returncode, ran.stderr) == (
            1, "started without the one listening socket its socket unit passes\n")


class TestCertificate:
    """The authority a job machine trusts, and what it vouches for."""

    def test_it_names_every_tls_publisher_and_no_key_of_the_authority_is_left(
        self, authority: Path,
    ) -> None:
        """One certificate, for the list's names alone; nobody can sign another."""
        shown = subprocess.run(
            ["openssl", "x509", "-in", authority / "server.pem", "-noout", "-ext",
             "subjectAltName"], check=True, capture_output=True, text=True,
        ).stdout
        names = {part.strip().removeprefix("DNS:") for part in shown.splitlines()[1].split(",")}
        assert names == TLS_PUBLISHERS
        assert not names & PLAIN_PUBLISHERS
        assert sorted(path.name for path in authority.iterdir()) == ["ca.crt", "server.pem"]
        assert "PRIVATE KEY" not in (authority / "ca.crt").read_text(encoding="utf-8")

    def test_a_client_that_does_not_trust_it_is_not_served(self, inputs: Inputs) -> None:
        """This host's own programs, and any machine without the authority, refuse it."""
        connection = http.client.HTTPSConnection("127.0.0.1", inputs.port, timeout=20)
        connection.set_tunnel("pypi.org", 443)
        with pytest.raises(ssl.SSLCertVerificationError):
            connection.request("GET", "/simple/demo/")
