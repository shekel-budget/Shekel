"""A stand-in for the publishers of CI's inputs, and a filler that asks nobody else.

The stand-in is an HTTP proxy that answers for every site, under a certificate only these tests
trust, so the filler's own program asks for the publishers' real addresses and nothing reaches the
internet.  The commit is ``test_pins.py``'s, its made-up digests changed for what is served's.
"""

import base64
import gzip
import hashlib
import io
import json
import subprocess
import tarfile
import zipfile
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from filler import Branches, Filler, Wanted, started
from pins import Pin
from server import InputsHandler, InputsServer
from stock import Stock
from store import pinned_ref
from test_pins import COMPILED, HUB, PYPI, SMALL, SMALL_PINS, commit_all

TOOL = "https://github.com/acme/tool/releases/download/@1/tool"
WHEEL = f"{PYPI}/wheel-1-py3-none-any.whl"
WHEEL_PAGE = "https://pypi.org/simple/wheel/"
PYTHON = ("https://releases.astral.sh/github/python-build-standalone/releases/download/2026/"
          "cpython-3.14.1%2B2026-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz")
OCI = "application/vnd.oci.image"
DEBIAN = "https://deb.debian.org/debian/"
RELEASE = "dists/trixie/InRelease"
# SMALL's inputs that a commit pins: all but Debian's packages.
INPUTS = [pin for pin in SMALL_PINS if pin.kind != "debian"]
# A site no filler may ask, which the stand-in would answer for all the same.
ELSEWHERE = "elsewhere.example"
# What the stand-in says to a request: a status, headers and a body.
Said = tuple[int, dict[str, str], bytes]


def sha256_of(content: bytes) -> str:
    """The sha256 of ``content``."""
    return hashlib.sha256(content).hexdigest()


def layer_of(files: dict[str, bytes]) -> bytes:
    """An image's layer holding ``files``, each a program."""
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as layer:
        for name, content in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(content)
            member.mode = 0o755
            layer.addfile(member, io.BytesIO(content))
    return gzip.compress(packed.getvalue(), 1, mtime=0)


def wheel_of(name: str, version: str, files: dict[str, str]) -> bytes:
    """A wheel of the package ``name``, for any Python, that installs ``files``."""
    about = f"{name}-{version}.dist-info"
    files = files | {
        f"{about}/METADATA": metadata_of(name, version),
        f"{about}/WHEEL":
            "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    record = ""
    for path, text in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest())
        record += f"{path},sha256={digest.rstrip(b'=').decode()},{len(text)}\n"
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        for path, text in (files | {f"{about}/RECORD": f"{record}{about}/RECORD,,\n"}).items():
            archive.writestr(zipfile.ZipInfo(path), text)
    return packed.getvalue()


def metadata_of(name: str, version: str) -> str:
    """The metadata in ``wheel_of``'s wheel."""
    return f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"


def tool_of(version: str) -> bytes:
    """The wheel of the build tool ``wheel``, which builds a source by copying out the one wheel
    that the source carries.
    """
    return wheel_of("wheel", version, {"wheel_backend.py": """import pathlib, shutil
def build_wheel(folder, config_settings=None, metadata_directory=None):
    built, = pathlib.Path().glob("*.whl")
    return pathlib.Path(shutil.copy(built, folder)).name
"""})


def _stub_uv(python: bytes) -> bytes:
    """A program that answers as uv does, knowing one Python: its address and its sha256."""
    listed = json.dumps([{"url": PYTHON}])
    file = PYTHON.rpartition("/releases/download/")[2].replace("%2B", "+")
    return f"""#!/bin/bash
set -eu
[[ $SANDBOXED == 1 && $UV_OFFLINE == 1 && $3 == 3.14 ]]
[[ $2 == list ]] && {{ echo '{listed}'; exit; }}
[[ $2 == install && $5 == --mirror ]]
echo "{sha256_of(python)}  ${{6#file://}}/{file}" | sha256sum --check --quiet
""".encode()


# An apt that knows the Debian ``Site.debian`` serves.  It refuses what the real one does: a list
# that is not signed, a file that is not the one its list names, and a package no list names.  It
# refuses to run at all beside a file the image deleted.
STUB_APT = b"""#!/usr/bin/env python3
import hashlib, json, sys, urllib.request
from pathlib import Path

root = Path(sys.argv[0]).parents[2]
lists = root / "var/lib/apt/lists/packages"
left = [root / "etc/apt/deleted", root / "var/lib/apt/lists/older", *root.rglob(".wh.*")]
if any(path.exists() for path in left):
    sys.exit("E: a file the image deleted is here, or the mark that deletes it")

def fetch(path, sha256=None):
    with urllib.request.urlopen(f"http://deb.debian.org/debian/{path}") as answer:
        content = answer.read()
    if sha256 not in (None, hashlib.sha256(content).hexdigest()):
        sys.exit(f"E: Failed to fetch {path}  Hash Sum mismatch")
    return content

# Without this option a failed update is a warning, as it is to the real one.
strict = "APT::Update::Error-Mode=any" in sys.argv
words = [word for word in sys.argv[1:] if "=" not in word]
act, *names = [word for word in words if word not in ("-o", "-y", "--no-install-recommends")]
if act == "update":
    signed, path = fetch("dists/trixie/InRelease").decode().split()
    if signed != "signed":
        sys.exit("E: The repository is not signed." if strict else 0)
    lists.write_bytes(fetch(path, path.rpartition("/")[2]))
    sys.exit()
mode, *names = names
listed = json.loads(lists.read_text())
for name in names:
    if name not in listed:
        sys.exit(f"E: Unable to locate package {name}")
    if mode == "--download-only":
        fetch(*listed[name])
"""
# The image apt runs in, whose upper layer deletes one of the lower's files and empties a folder.
PYTHON_LAYERS = (
    layer_of({"etc/apt/deleted": b"", "var/lib/apt/lists/older": b""}),
    layer_of({"etc/apt/.wh.deleted": b"", "var/lib/apt/lists/.wh..wh..opq": b"",
              "var/lib/apt/lists/lock": b"", "usr/bin/apt-get": STUB_APT}),
)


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
        if "/manifests/" in address and f"{OCI}.index.v1+json" not in self.headers["Accept"]:
            status, headers, body = 404, {}, b"a list of images, which was not asked for"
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
            "1": self.tool_page({"1": WHEEL})["1"], "2": self.serve(COMPILED, b"compiled"),
            "3": self.serve(f"{PYPI}/pure-1%2Bb-py2.py3-none-any.whl", b"pure"),
            "4": self.serve(f"{PYPI}/source_only.tar.gz", b"source"),
            "5": self._released(TOOL, b"tool"),
            "a": self.image("https://ghcr.io/v2/astral-sh/uv", layer_of({"uv": _stub_uv(python)})),
            "b": self.image(f"{HUB}/library/python", *PYTHON_LAYERS),
            "c": self.image(f"{HUB}/library/postgres", layer_of({"postgres": b"one"})),
            "d": self.image(f"{HUB}/valkey/valkey", layer_of({"valkey": b"valkey"})),
            "e": self.image(f"{HUB}/library/postgres", layer_of({"postgres": b"two"})),
        }
        self.commits = {"1": self._action("first"), "2": self._action("second"),
                        "3": self._action("third")}
        self.tag("third", "v3.0.1", self.commits["3"], "--annotate", "--message", "The release.")
        self.serve(PYTHON, python)
        self.debian({"openssl": "3.5-1", "libpq-dev": "17-1", "g++": "14-1", "libpq5": "17-1"})

    def serve(self, address: str, body: bytes, status: int = 200, **headers: str) -> str:
        """Serve ``body`` at ``address``, and return its sha256."""
        self.served[address] = lambda signed: (status, headers, body)
        return sha256_of(body)

    def redirect(self, address: str, target: str) -> None:
        """Send whoever asks for ``address`` on to ``target``."""
        self.serve(address, b"", 302, Location=target)

    def _released(self, address: str, body: bytes) -> str:
        """Serve ``body`` as GitHub does a release's file, from a store of its own."""
        stored = f"https://release-assets.githubusercontent.com/{sha256_of(body)}"
        self.redirect(address, stored)
        return self.serve(stored, body)

    def tool_page(self, versions: dict[str, str]) -> dict[str, str]:
        """Serve each version of the build tool ``wheel`` at its address, and the tool's page,
        which lists one more that is not served; the sha256 of each version's wheel.
        """
        served = {version: self.serve(address, tool_of(version))
                  for version, address in versions.items()}
        files = [{"url": f"{PYPI}/wheel-0-py3-none-any.whl", "hashes": {"sha256": "0" * 64}}]
        files += [{"url": versions[version], "hashes": {"sha256": sha256},
                   "core-metadata": {"sha256": "0" * 64}} for version, sha256 in served.items()]
        self.serve(WHEEL_PAGE, json.dumps({"files": files}).encode())
        return served

    def debian(self, versions: dict[str, str], signed: str = "signed") -> dict[str, str]:
        """Serve a Debian of one suite holding each package of ``versions``, as STUB_APT reads it;
        the address apt asks for each of its files by, by the file's name.
        """
        packages = {name: f"pool/main/{name.replace('+', '%2b')}_{version}_amd64.deb"
                    for name, version in versions.items()}
        listed = json.dumps({name: [path, self.serve(f"{DEBIAN}{path}", path.encode())]
                             for name, path in packages.items()}).encode()
        by_hash = f"dists/trixie/main/by-hash/SHA256/{sha256_of(listed)}"
        self.serve(f"{DEBIAN}{by_hash}", listed)
        self.serve(f"{DEBIAN}{RELEASE}", f"{signed} {by_hash}".encode())
        return {name: f"{DEBIAN.replace('https', 'http')}{path}"
                for name, path in ({"release": RELEASE, "list": by_hash} | packages).items()}

    def image(self, repository: str, *layers: bytes) -> str:
        """Serve an image for two platforms, with a record of how each was built; its digest."""
        listed = []
        for platform in ("arm64", "amd64"):
            image = self._manifest(repository, json.dumps({"for": platform}).encode(), *layers)
            record = self._manifest(repository, b"{}", f"{repository} for {platform}".encode())
            listed += [
                {"digest": image, "platform": {"os": "linux", "architecture": platform}},
                {"digest": record, "platform": {"os": "unknown", "architecture": "unknown"},
                 "annotations": {"vnd.docker.reference.digest": image}}]
        body = json.dumps({"mediaType": f"{OCI}.index.v1+json", "manifests": listed}).encode()
        return self.signed_in(repository, "manifests", body).removeprefix("sha256:")

    def _manifest(self, repository: str, config: bytes, *layers: bytes) -> str:
        """Serve one image's manifest, settings and layers; the manifest's digest."""
        blobs = [{"digest": self.signed_in(repository, "blobs", blob)}
                 for blob in (config, *layers)]
        return self.signed_in(repository, "manifests", json.dumps(
            {"mediaType": f"{OCI}.manifest.v1+json", "config": blobs[0], "layers": blobs[1:]},
        ).encode())

    def signed_in(self, repository: str, kind: str, body: bytes) -> str:
        """Serve ``body`` by its digest to whoever has signed in, a layer from another site."""
        host, _, name = repository.removeprefix("https://").partition("/v2/")
        realm = "https://ghcr.io/token" if host == "ghcr.io" else "https://auth.docker.io/token"
        self.serve(f"{realm}?service=images&scope=repository%3A{name.replace('/', '%2F')}%3Apull",
                   json.dumps({"token": f"for {name}"}).encode())
        ask = f'Bearer realm="{realm}",service="images",scope="repository:{name}:pull"'
        digest = f"sha256:{sha256_of(body)}"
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

    def tag(self, name: str, tag: str, commit: str, *options: str) -> None:
        """Make ``tag`` name ``commit`` in the repository ``acme/NAME`` as it is served."""
        subprocess.run(["git", "-C", self._published(name), "-c", "user.name=t", "-c",
                        "user.email=t@example.com", "-c", "tag.gpgSign=false", "tag", "--force",
                        *options, tag, commit], check=True, capture_output=True)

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
        pin, = (pin for pin in map(self.pin, INPUTS) if pin.address.startswith(address))
        return pin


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

    def started(self, size_limit: int = 10 ** 8, others: Sequence[Path] = ()) -> Filler:
        """A filler as its program starts one, on the same store and state, which follows the
        repositories at ``others`` too.
        """
        state = self.folder / "state"
        return started(Branches([str(self.gitea), *map(str, others)], state / "repository.git"),
                       Stock(self.store, size_limit), Wanted(state / "wanted.json"))

    def push(self, files: dict[str, str]) -> None:
        """Commit ``files`` to the branch checked out."""
        for name, text in files.items():
            (self.gitea / name).parent.mkdir(parents=True, exist_ok=True)
            (self.gitea / name).write_text(text, encoding="utf-8")
        commit_all(self.gitea)

    def move_action(self, content: bytes, name: str = "first", tag: str = "v3.0.1") -> str:
        """Publish a commit of the action ``acme/NAME`` holding ``content``, push one that names
        it, and return its own.  The one pushed names the release of ``acme/third`` by ``tag``.
        """
        old = self.site.commits[{"first": "1", "third": "3"}[name]]
        (self.folder / name / "action.yml").write_bytes(content)
        commit_all(self.folder / name)
        moved = self.site.publish(name)
        self.push({path: self.site.real(SMALL[path]).replace(old, moved).replace("v3.0.1", tag)
                   for path in (".github/workflows/ci.yml", ".github/actions/ours/action.yml")})
        return moved

    def tags(self, name: str) -> dict[str, tuple[str, str]]:
        """The tags stored of the action ``acme/NAME``, each with the kind and id of what it
        names.
        """
        listed = subprocess.run(
            ["git", "-C", self.store / "git" / "github.com" / "acme" / f"{name}.git",
             "for-each-ref", "--format=%(refname:lstrip=2) %(objecttype) %(objectname)",
             "refs/tags"], check=True, capture_output=True, text=True).stdout
        return {tag: (kind, named) for tag, kind, named in map(str.split, listed.splitlines())}

    def git(self, *arguments: str) -> None:
        """Run git in the repository followed."""
        subprocess.run(["git", "-C", self.gitea, *arguments], check=True, capture_output=True)

    def held(self) -> list[Pin]:
        """Those of INPUTS the store holds."""
        stock = Stock(self.store, 0)
        return [pin for pin in map(self.site.pin, INPUTS) if stock.holds(pin)]

    def age(self, pin: Pin, days: int) -> None:
        """Say that a branch last named ``pin`` that many days ago."""
        path = self.folder / "state" / "wanted.json"
        day = (datetime.now(UTC).date() - timedelta(days=days)).isoformat()
        rows = [[*row[:3], day if row[:3] == [pin.kind, pin.address, pin.fingerprint] else row[3]]
                for row in json.loads(path.read_text(encoding="utf-8"))]
        path.write_text(json.dumps(rows), encoding="utf-8")
