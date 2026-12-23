"""What a commit's packages download: each file fetched with the network and given to a build
without it, and each refusal.

Every address is a throwaway site's on this machine (``Site``), which answers over TLS under a
certificate only these tests trust, so no test reaches the internet.
"""

import hashlib
import io
import re
import ssl
import subprocess
import tarfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from build import FILE, Entry
from refusal import Refusal
from sandbox import LIMIT, systemd_run
from throwaway import Build, directly, pkgbuild

# A program a package downloads, and what its package() does with it.
_PROGRAM = b"\x7fELF, a program\0"
_INSTALLS = 'install -Dm755 "$srcdir/tool" "$pkgdir/usr/bin/tool"'

# An address no test asks, and a sha256 for it.
_NAMED = "https://localhost/tool"
_SUM = "0" * 64


def _sha256(content: bytes) -> str:
    """``content``'s sha256."""
    return hashlib.sha256(content).hexdigest()


class Site(ThreadingHTTPServer):
    """A site on this machine that answers with the files a test gives it."""

    def __init__(self, pem: Path | None) -> None:
        """Answer at a free port: over TLS, under the key and certificate of the file ``pem``, or
        over plain http when it is None."""
        super().__init__(("127.0.0.1", 0), _Answer)
        self.pem = pem
        # Each path to the file it answers with, or to the address it sends the client on to.
        self.files: dict[str, bytes] = {}
        self.moved: dict[str, str] = {}
        # Each path it was asked for, in order.
        self.asked: list[str] = []
        if pem is not None:
            secured = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            secured.load_cert_chain(pem)
            self.socket = secured.wrap_socket(self.socket, server_side=True)

    def address(self, path: str) -> str:
        """The address of ``path`` here."""
        return f"http{'s' if self.pem else ''}://localhost:{self.server_address[1]}{path}"

    def sandbox(self, command: list[str], environment: dict[str, str],
                network: bool) -> list[str]:
        """What ``throwaway.directly`` runs, trusting this site's certificate when it has the
        network."""
        trusting = {"CURL_CA_BUNDLE": str(self.pem)} if network else {}
        return directly(command, environment | trusting, network)


class _Answer(BaseHTTPRequestHandler):
    """One request of a ``Site``'s."""

    server: Site

    def do_GET(self) -> None:  # pylint: disable=invalid-name
        """Answer with the path's file, or send the client on, or say there is none.

        Pylint: ``invalid-name`` -- http.server calls a method by the request's own name.
        """
        self.server.asked.append(self.path)
        content = self.server.files.get(self.path, b"")
        if self.path in self.server.moved:
            self.send_response(302)
            self.send_header("Location", self.server.moved[self.path])
        else:
            self.send_response(200 if self.path in self.server.files else 404)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format: str, *args: object) -> None:
        """Print nothing: ``Site.asked`` holds what was asked."""


@contextmanager
def _answering(pem: Path | None) -> Iterator[Site]:
    """A ``Site`` made with ``pem``, answering until the block ends."""
    with Site(pem) as site:
        answering = threading.Thread(target=site.serve_forever, args=[0.01])
        answering.start()
        try:
            yield site
        finally:
            site.shutdown()
            answering.join()


@pytest.fixture(name="site")
def _site(tmp_path: Path) -> Iterator[Site]:
    """A site over TLS that holds no file yet."""
    key, certificate = tmp_path / "site.key", tmp_path / "site.crt"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
                    "ec_paramgen_curve:P-256", "-noenc", "-subj", "/CN=localhost", "-addext",
                    "subjectAltName=DNS:localhost", "-keyout", key, "-out", certificate],
                   check=True, capture_output=True)
    pem = tmp_path / "site.pem"
    pem.write_bytes(key.read_bytes() + certificate.read_bytes())
    with _answering(pem) as site:
        yield site


def _naming(sources: str, sums: str, body: str = "true") -> dict[str, str]:
    """A commit's files holding alpha, whose ``source`` and ``sha256sums`` hold the bash words
    ``sources`` and ``sums``, and whose package() runs ``body``."""
    return {"packages/alpha/PKGBUILD": pkgbuild(
        "alpha", body, f"source=({sources})\nsha256sums=({sums})")}


def _unasked(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
    """The build run as the test, failing the test when anything is fetched."""
    assert not network, f"{command} was given the network"
    return directly(command, environment, network)


def test_a_build_is_given_the_files_its_package_names(
        built: Build, site: Site, capsys: pytest.CaptureFixture[str]) -> None:
    """alpha installs the program in the archive it names, by a pin it reads from a list kept
    elsewhere in the tree, and beta a file it names, as they were served: each address is printed
    with its sha256, and asked once."""
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as packed:
        info = tarfile.TarInfo("tool")
        info.size = len(_PROGRAM)
        packed.addfile(info, io.BytesIO(_PROGRAM))
    site.files = {"/v1/tool_1.0.tar.gz": archive.getvalue(), "/list": b"a list\n"}
    tool, tool_sum = site.address("/v1/tool_1.0.tar.gz"), _sha256(archive.getvalue())
    listed, listed_sum = site.address("/list"), _sha256(b"a list\n")
    alpha, beta = built({
        "pins": f"tool {tool_sum} {tool}\n",
        "packages/alpha/PKGBUILD": pkgbuild(
            "alpha", _INSTALLS,
            'read -r _ _sum _address <"$startdir/../../pins"\n'
            'source=("$_address")\nsha256sums=("$_sum")'),
        "packages/beta/PKGBUILD": pkgbuild(
            "beta", 'install -Dm644 "$srcdir/list" "$pkgdir/etc/list"',
            f"source=({listed})\nsha256sums=({listed_sum})")}, site.sandbox)
    assert alpha.entries["usr/bin/tool"] == Entry(FILE, 0o755, _PROGRAM)
    assert beta.entries["etc/list"] == Entry(FILE, 0o644, b"a list\n")
    assert capsys.readouterr().out == (f"alpha downloads {tool}, sha256 {tool_sum}\n"
                                       f"beta downloads {listed}, sha256 {listed_sum}\n")
    assert site.asked == ["/v1/tool_1.0.tar.gz", "/list"]


def test_only_curl_has_the_network_and_it_is_given_an_address_alone(
        built: Build, site: Site) -> None:
    """makepkg, which runs the commit's code, is run with no network each time.  curl alone has
    it, given the address, no file of the commit's, and no environment but its path."""
    site.files = {"/tool": _PROGRAM}
    ran = []

    def recording(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
        """The site's sandbox, noting what is run and whether it has the network."""
        ran.append((command[0], command[-1], environment if network else {}, network))
        return site.sandbox(command, environment, network)
    built(_naming(site.address("/tool"), _sha256(_PROGRAM)), recording)
    assert ran == [("/bin/sh", "alpha", {}, False),
                   ("/usr/bin/curl", site.address("/tool"), {"PATH": "/usr/bin"}, True),
                   ("/bin/sh", "alpha", {}, False)]


def test_packages_that_name_no_download_fetch_nothing(
        built: Build, capsys: pytest.CaptureFixture[str]) -> None:
    """A commit whose packages name no source runs nothing with the network, and says nothing of
    downloads."""
    alpha = built({"packages/alpha/PKGBUILD": pkgbuild(
        "alpha", 'install -Dm644 /dev/null "$pkgdir/etc/alpha"')}, _unasked)[0]
    assert "etc/alpha" in alpha.entries
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("address", [
    "http://localhost/tool", "ftp://localhost/tool", "file:///etc/passwd",
    "git+https://localhost/tool.git", "tool.conf", "tool::https://localhost/tool",
    "https://josh:word@localhost/tool", "https://localhost/tool?version=1",
    "https://localhost/tool#v1", "https://localhost/", "https://localhost",
    "https://localhost/../.tool", "https://localhost/to{o,a}l", "https://localhost/a tool"])
def test_a_download_that_is_not_plain_https_is_refused(built: Build, address: str) -> None:
    """Another protocol, a repository, a file of the package's own, a rename, a login, a query, a
    fragment, no file's name, or a character curl or makepkg could take for more than itself:
    refused before anything is fetched."""
    with pytest.raises(Refusal, match=(
            r"^packages/alpha/PKGBUILD names the download '.*', which is not a plain "
            r"https://HOST/PATH/FILE$")) as refused:
        built(_naming(f"'{_NAMED}' '{address}'", f"{_SUM} {_SUM}"), _unasked)
    assert repr(address) in str(refused.value)


@pytest.mark.parametrize(("sums", "refused"), [
    ("", "names 2 downloads and 0 sha256sums: each download has one"),
    (_SUM, "names 2 downloads and 1 sha256sums: each download has one"),
    (f"{_SUM} {_SUM} {_SUM}", "names 2 downloads and 3 sha256sums: each download has one"),
    (f"{_SUM} SKIP", f"gives {_NAMED}2 the sha256 'SKIP', which is not 64 lower-case"),
    (f"{_SUM} {_SUM[1:]}", f"gives {_NAMED}2 the sha256 '{_SUM[1:]}', which is not 64"),
])
def test_a_download_with_no_sha256_is_refused(built: Build, sums: str, refused: str) -> None:
    """A sum missing, one too many, SKIP, or one cut short: refused before anything is fetched."""
    with pytest.raises(Refusal, match=f"^packages/alpha/PKGBUILD {re.escape(refused)}"):
        built(_naming(f"{_NAMED} {_NAMED}2", sums), _unasked)


def test_a_download_for_one_architecture_is_refused(built: Build) -> None:
    """A source_x86_64 array, whose sums an apply would not check: refused before anything is
    fetched."""
    text = pkgbuild("alpha", "true", f"source_x86_64=({_NAMED})\nsha256sums_x86_64=({_SUM})")
    with pytest.raises(Refusal, match="^packages/alpha/PKGBUILD names downloads in source_x86_64: "
                                      "a package names each in source, for every architecture$"):
        built({"packages/alpha/PKGBUILD": text.replace("arch=(any)", "arch=(x86_64)")}, _unasked)


def test_a_file_other_than_the_one_named_is_refused(built: Build, site: Site) -> None:
    """The address answers with another file than the one whose sha256 is named: refused, with no
    package built."""
    site.files = {"/tool": b"another program"}
    ran = []

    def recording(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
        """The site's sandbox, noting each program run."""
        ran.append(command[0])
        return site.sandbox(command, environment, network)
    with pytest.raises(Refusal, match=(
            f"^{re.escape(site.address('/tool'))} is not the file its package names: its sha256 "
            f"is {_sha256(b'another program')}, not {_sha256(_PROGRAM)}$")):
        built(_naming(site.address("/tool"), _sha256(_PROGRAM)), recording)
    assert ran == ["/bin/sh", "/usr/bin/curl"]


def test_a_file_the_site_does_not_have_is_refused(built: Build, site: Site) -> None:
    """The address answers 404, with a page: refused, quoting curl, though the page's sha256 is
    the one named."""
    with pytest.raises(Refusal, match=(f"^{re.escape(site.address('/tool'))} cannot be fetched, "
                                       r"exit 22: curl: .*404")):
        built(_naming(site.address("/tool"), _sha256(b"")), site.sandbox)


def test_a_download_is_followed_where_the_site_sends_it(built: Build, site: Site) -> None:
    """The address sends curl on to another over https, as a GitHub release's does: the file there
    is taken, under the first address's name."""
    site.files = {"/assets/1234": _PROGRAM}
    site.moved = {"/tool": site.address("/assets/1234")}
    alpha = built(_naming(site.address("/tool"), _sha256(_PROGRAM),
                          _INSTALLS), site.sandbox)[0]
    assert alpha.entries["usr/bin/tool"].content == _PROGRAM


def test_a_download_sent_on_to_plain_http_is_refused(built: Build, site: Site) -> None:
    """The address sends curl on to one over http: refused, and never asked."""
    with _answering(None) as plain:
        plain.files = {"/tool": _PROGRAM}
        site.moved = {"/tool": plain.address("/tool")}
        with pytest.raises(Refusal, match=r"cannot be fetched, exit 1: curl: \(1\) .*http"):
            built(_naming(site.address("/tool"), _sha256(_PROGRAM)), site.sandbox)
        assert not plain.asked


def test_makepkg_checks_each_download_again(built: Build, site: Site) -> None:
    """A PKGBUILD that names another sha256 when it is built than when it is listed, which root
    checked: makepkg refuses the file."""
    site.files = {"/tool": _PROGRAM}
    with pytest.raises(Refusal, match="(?s)packages failed, exit .*tool ... FAILED"):
        built({"packages/alpha/PKGBUILD": pkgbuild(
            "alpha", "true", f"source=({site.address('/tool')})\nsha256sums=({_SUM})\n"
                             f"((PRINTSRCINFO)) && sha256sums=({_sha256(_PROGRAM)})")},
              site.sandbox)


@pytest.mark.parametrize(("network", "private"), [(False, "yes"), (True, "no")])
def test_a_command_has_the_network_only_when_it_is_given_it(network: bool, private: str) -> None:
    """The systemd-run command line of an apply, which only root can start: a throwaway account, no
    home folders, a limit, and a network of its own, with nothing on it, unless it is given the
    host's."""
    assert systemd_run(["/usr/bin/true", "a"], {"KEY": "value"}, network) == [
        "/usr/bin/systemd-run", "--quiet", "--wait", "--pipe", "--collect", "--service-type=exec",
        "--property=DynamicUser=yes", f"--property=PrivateNetwork={private}",
        "--property=ProtectHome=yes", f"--property=RuntimeMaxSec={LIMIT}", "--setenv=KEY=value",
        "/usr/bin/true", "a"]
