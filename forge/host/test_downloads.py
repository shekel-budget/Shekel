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
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from build import FILE, Entry
from refusal import Refusal
from sandbox import LIMIT, systemd_run
from throwaway import Build, directly, pkgbuild

# A program a package downloads, and what its package() does with it.
_PROGRAM = b"\x7fELF, a program\0"
_INSTALLS = 'install -Dm755 "$HOMELAB_APPLY_DOWNLOADS/tool" "$pkgdir/usr/bin/tool"'

# The most a download may hold, in bytes.
_LARGEST = 100 * 1024 * 1024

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
        # Each path whose file it sends without saying how long it is.
        self.unsized: set[str] = set()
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
        if self.path not in self.server.unsized:
            self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        # curl leaves in the middle of a file too large for it.
        with suppress(ConnectionError, ssl.SSLError):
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


def _pinning(pin: str, body: str = "true", named: str = "pins/list tool\n") -> dict[str, str]:
    """A commit's files holding alpha, whose ``downloads`` holds ``named``, a list whose lines are
    ``pin`` and another tool's, and a package() that runs ``body``."""
    return {"pins/list": f"# tool is a program.\ntoolbox {_SUM} {_NAMED}box\n{pin}\n",
            "packages/alpha/downloads": named,
            "packages/alpha/PKGBUILD": pkgbuild("alpha", body)}


def _unasked(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
    """The build run as the test, failing the test when anything is fetched."""
    assert not network, f"{command} was given the network"
    return directly(command, environment, network)


def test_a_build_is_given_the_files_its_package_names(
        built: Build, site: Site, capsys: pytest.CaptureFixture[str]) -> None:
    """alpha installs the program in the archive it names, and beta two files it names, one in a
    list of its own folder's, as they were served: each address is printed with its sha256, and
    asked once, and no other the lists hold is."""
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as packed:
        info = tarfile.TarInfo("tool")
        info.size = len(_PROGRAM)
        packed.addfile(info, io.BytesIO(_PROGRAM))
    site.files = {"/v1/tool_1.0.tar.gz": archive.getvalue(), "/one": b"one\n", "/two": b"two\n"}
    tool, tool_sum = site.address("/v1/tool_1.0.tar.gz"), _sha256(archive.getvalue())
    one, one_sum = site.address("/one"), _sha256(b"one\n")
    two, two_sum = site.address("/two"), _sha256(b"two\n")
    alpha, beta = built({
        "pins": f"# A list.\n\nother {_SUM} {_NAMED}\ntool {tool_sum} {tool}\n"
                f"one {one_sum} {one}\n",
        "packages/alpha/downloads": "# What it downloads.\n\npins tool\n",
        "packages/alpha/PKGBUILD": pkgbuild(
            "alpha", 'bsdtar -x -O -f "$HOMELAB_APPLY_DOWNLOADS/tool" tool >"$srcdir/tool"\n'
                     'install -Dm755 "$srcdir/tool" "$pkgdir/usr/bin/tool"'),
        "packages/beta/pins": f"two.txt {two_sum} {two}\n",
        "packages/beta/downloads": "pins one\npackages/beta/pins two.txt\n",
        "packages/beta/PKGBUILD": pkgbuild(
            "beta", 'install -Dm644 -t "$pkgdir/etc" "$HOMELAB_APPLY_DOWNLOADS"/*')}, site.sandbox)
    assert alpha.entries["usr/bin/tool"] == Entry(FILE, 0o755, _PROGRAM)
    assert {path: entry for path, entry in beta.entries.items() if entry.kind == FILE} == {
        "etc/one": Entry(FILE, 0o644, b"one\n"), "etc/two.txt": Entry(FILE, 0o644, b"two\n")}
    assert capsys.readouterr().out == (f"alpha downloads {tool}, sha256 {tool_sum}\n"
                                       f"beta downloads {one}, sha256 {one_sum}\n"
                                       f"beta downloads {two}, sha256 {two_sum}\n")
    assert site.asked == ["/v1/tool_1.0.tar.gz", "/one", "/two"]


def test_nothing_of_the_commits_is_run_before_the_fetch_nor_with_the_network(
        built: Build, site: Site) -> None:
    """curl is run first, with the network, given the address, no file of the commit's, and no
    environment but its path; then makepkg, which runs the commit's code, once, with no
    network."""
    site.files = {"/tool": _PROGRAM}
    ran = []

    def recording(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
        """The site's sandbox, noting what is run and whether it has the network."""
        ran.append((command[0], command[-1], environment if network else {}, network))
        return site.sandbox(command, environment, network)
    built(_pinning(f"tool {_sha256(_PROGRAM)} {site.address('/tool')}"), recording)
    assert ran == [("/usr/bin/curl", site.address("/tool"), {"PATH": "/usr/bin"}, True),
                   ("/bin/sh", "alpha", {}, False)]


def test_packages_that_name_no_download_fetch_nothing(
        built: Build, capsys: pytest.CaptureFixture[str]) -> None:
    """A commit whose packages have no file ``downloads`` runs nothing with the network, and says
    nothing of downloads."""
    alpha = built({"packages/alpha/PKGBUILD": pkgbuild(
        "alpha", 'install -Dm644 /dev/null "$pkgdir/etc/alpha"')}, _unasked)[0]
    assert "etc/alpha" in alpha.entries
    assert capsys.readouterr().out == ""


def test_a_source_the_pkgbuild_names_is_not_fetched_for_it(built: Build) -> None:
    """A PKGBUILD that names a download in ``source``: it is fetched by nobody, so the build, which
    an apply gives no network, fails on it."""
    with pytest.raises(Refusal, match=r"(?s)packages failed, exit .*Failure while downloading "
                                      r"https://localhost:1/tool"):
        built({"packages/alpha/PKGBUILD": pkgbuild(
            "alpha", "true", f"source=(https://localhost:1/tool)\nsha256sums=({_SUM})\n"
                             "DLAGENTS=('https::/usr/bin/false')")}, _unasked)


@pytest.mark.parametrize("address", [
    "http://localhost/tool", "ftp://localhost/tool", "file:///etc/passwd",
    "git+https://localhost/tool.git", "tool.conf", "tool::https://localhost/tool",
    "https://josh:word@localhost/tool", "https://localhost/tool?version=1",
    "https://localhost/tool#v1", "https://localhost/", "https://localhost",
    "https://localhost/../.tool", "https://localhost/to{o,a}l", "https://localhost/a tool"])
def test_a_download_that_is_not_plain_https_is_refused(built: Build, address: str) -> None:
    """Another protocol, a repository, a file of the package's own, a rename, a login, a query, a
    fragment, no file's name, or a character curl could take for more than itself: refused before
    anything is fetched."""
    _refused_pin(built, f"tool {_SUM} {address}")


@pytest.mark.parametrize("pin", [
    "tool", f"tool {_NAMED}", f"tool {_SUM}", f"tool SKIP {_NAMED}", f"tool {_SUM[1:]} {_NAMED}",
    f"tool {'A' * 64} {_NAMED}", f"tool {_NAMED} {_SUM}", f"tool {_SUM} {_NAMED} {_SUM}"],
    ids=["no more", "no sum", "no address", "SKIP", "cut short", "upper case", "swapped",
         "two sums"])
def test_a_download_with_no_sha256_is_refused(built: Build, pin: str) -> None:
    """A sum missing, SKIP, one cut short or in capitals, or a line of another shape: refused
    before anything is fetched."""
    _refused_pin(built, pin)


def _refused_pin(built: Build, pin: str) -> None:
    """Assert that beta, which names the tool a list gives the line ``pin``, is refused, quoting
    the line, before anything is fetched: the file alpha names, whose pin is right, too."""
    files = _pinning(pin, named="pins/list toolbox\n") | {
        "packages/beta/downloads": "pins/list tool\n",
        "packages/beta/PKGBUILD": pkgbuild("beta", "true")}
    with pytest.raises(Refusal) as refused:
        built(files, _unasked)
    assert str(refused.value) == (
        f"packages/beta/downloads names tool in pins/list, whose line for it, {pin!r}, is not "
        f"its name, a sha256 of 64 lower-case hexadecimal digits and a plain "
        f"https://HOST/PATH/FILE")


@pytest.mark.parametrize(("named", "refused"), [
    ("pins/list saw", "names saw in pins/list, which has 0 lines for it, not one"),
    ("pins/list tool", "names tool in pins/list, which has 2 lines for it, not one"),
    ("pins/list toolbox\npins/list toolbox", "names toolbox twice"),
    ("pins/list", "holds the line 'pins/list', which is not a list's path and a name in it"),
    ("pins/list toolbox tool", "holds the line 'pins/list toolbox tool', which is not"),
    ("pins/list ../toolbox", "holds the line 'pins/list ../toolbox', which is not"),
    ("pins/list .", "holds the line 'pins/list .', which is not"),
    ("pins\0list toolbox", r"holds the line 'pins\x00list toolbox', which is not")])
def test_a_download_no_one_line_pins_is_refused(built: Build, named: str, refused: str) -> None:
    """A name the list lacks, one it gives two lines, one named twice, and a line that is not a
    path and a plain file's name: refused before anything is fetched."""
    files = _pinning(f"tool {_SUM} {_NAMED}\ntool {_SUM} {_NAMED}2", named=f"{named}\n")
    with pytest.raises(Refusal, match=f"^{re.escape(f'packages/alpha/downloads {refused}')}"):
        built(files, _unasked)


@pytest.mark.parametrize("listed", ["pins/none", "pins", "../pins/list", "/pins/list"])
def test_a_list_the_commit_does_not_hold_is_refused(built: Build, listed: str) -> None:
    """No such file in the commit, a folder, or a path out of the commit's tree: refused, quoting
    git, before anything is fetched."""
    with pytest.raises(Refusal, match=(rf"^git cat-file blob [0-9a-f]{{40}}:{re.escape(listed)} "
                                       rf"in shekel's mirror: fatal: ")):
        built(_pinning(f"tool {_SUM} {_NAMED}", named=f"{listed} tool\n"), _unasked)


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
        built(_pinning(f"tool {_sha256(_PROGRAM)} {site.address('/tool')}"), recording)
    assert ran == ["/usr/bin/curl"]


def test_a_file_the_site_does_not_have_is_refused(built: Build, site: Site) -> None:
    """The address answers 404, with a page: refused, quoting curl, though the page's sha256 is
    the one named."""
    with pytest.raises(Refusal, match=(f"^{re.escape(site.address('/tool'))} cannot be fetched, "
                                       r"exit 22: curl: .*404")):
        built(_pinning(f"tool {_sha256(b'')} {site.address('/tool')}"), site.sandbox)


def test_a_download_is_followed_where_the_site_sends_it(built: Build, site: Site) -> None:
    """The address sends curl on to another over https, as a GitHub release's does: the file there
    is taken."""
    site.files = {"/assets/1234": _PROGRAM}
    site.moved = {"/tool": site.address("/assets/1234")}
    alpha = built(_pinning(f"tool {_sha256(_PROGRAM)} {site.address('/tool')}", _INSTALLS),
                  site.sandbox)[0]
    assert alpha.entries["usr/bin/tool"].content == _PROGRAM


def test_a_download_sent_on_to_plain_http_is_refused(built: Build, site: Site) -> None:
    """The address sends curl on to one over http: refused, and never asked."""
    with _answering(None) as plain:
        plain.files = {"/tool": _PROGRAM}
        site.moved = {"/tool": plain.address("/tool")}
        with pytest.raises(Refusal, match=r"cannot be fetched, exit 1: curl: \(1\) .*http"):
            built(_pinning(f"tool {_sha256(_PROGRAM)} {site.address('/tool')}"), site.sandbox)
        assert not plain.asked


def test_an_answer_that_goes_on_is_stopped(built: Build, site: Site) -> None:
    """A site that sends more than 100 MiB, and never says how much it will send: curl stops, and
    the download is refused, though its sha256 is the one named."""
    site.files = {"/tool": bytes(_LARGEST + 1)}
    site.unsized = {"/tool"}
    with pytest.raises(Refusal, match=(f"^{re.escape(site.address('/tool'))} cannot be fetched, "
                                       r"exit 63: curl: \(63\) ")):
        built(_pinning(f"tool {_sha256(bytes(_LARGEST + 1))} {site.address('/tool')}"),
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
