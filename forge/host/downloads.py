"""The files a commit's packages download, which homelab-apply fetches before the build, since the
build has no network.

A ``PKGBUILD`` names each in ``source``, by its address, and its sha256 in ``sha256sums``, as
makepkg takes them.  makepkg lists them (``build.py``), root checks how each is named
(``_pinned``), and only then is any fetched (``_fetched``): by ``curl``, as a throwaway account
with the network, given one address and nothing of the commit's.  Root checks each file's sha256
and hands it to the build, where makepkg checks it again.

The listing runs the commit's code, so an address can carry what that code read on this host as a
throwaway account.  Each address is printed before the first is asked.
"""

import hashlib
import re
import subprocess
from dataclasses import dataclass

from convention import FOLDER
from refusal import Refusal
from sandbox import Sandbox

# An address a file is fetched from: ``https``, a host, perhaps a port, and a path that ends in the
# file's name.  It has no ``::``, by which makepkg renames a file, no login, no query, no fragment
# and nothing curl would read as a pattern.
_ADDRESS = re.compile(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?/(?:[A-Za-z0-9._~%@+=,-]+/)*"
                      r"[A-Za-z0-9][A-Za-z0-9._+-]*")
_SHA256 = re.compile(r"[0-9a-f]{64}")

# curl, which reads no settings file, fails on an HTTP error, and follows a redirect, but to
# https alone.
_CURL = ("/usr/bin/curl", "--disable", "--fail", "--silent", "--show-error", "--location",
         "--proto", "=https")


@dataclass(frozen=True)
class Download:
    """A file a package's build is given: the ``address`` it is fetched from, and its
    ``sha256``."""

    address: str
    sha256: str

    @property
    def file(self) -> str:
        """The name makepkg looks for the file by."""
        return self.address.rpartition("/")[2]


def downloaded(listings: dict[str, bytes], sandbox: Sandbox) -> dict[str, bytes]:
    """The files the packages ``listings`` names download, each fetched in ``sandbox``, by its
    package and name, ``NAME/FILE``.

    ``listings`` holds each package's name and makepkg's listing of it, its ``.SRCINFO``.  Raises
    Refusal when a download is named otherwise than ``_pinned`` takes, before any is fetched, and
    when one cannot be fetched or is not the file named.
    """
    pinned = [(name, download) for name, listing in listings.items()
              for download in _pinned(f"{FOLDER}/{name}/PKGBUILD", listing)]
    for name, download in pinned:
        print(f"{name} downloads {download.address}, sha256 {download.sha256}", flush=True)
    return {f"{name}/{download.file}": _fetched(download, sandbox) for name, download in pinned}


def _pinned(where: str, listing: bytes) -> list[Download]:
    """What the package whose ``PKGBUILD`` is ``where`` downloads, in order, from its ``listing``,
    makepkg's ``.SRCINFO``.

    Raises Refusal when an address is not a plain ``https`` one, when one has no sha256, or when
    one is for one architecture alone.
    """
    fields: dict[str, list[str]] = {}
    for line in listing.decode("utf-8", "replace").split("\n"):
        key, _, value = line.strip().partition(" = ")
        fields.setdefault(key, []).append(value)
    if apart := sorted(key for key in fields if key.startswith("source_")):
        raise Refusal(f"{where} names downloads in {', '.join(apart)}: a package names each in "
                      f"source, for every architecture")
    addresses, sums = fields.get("source", []), fields.get("sha256sums", [])
    for address in addresses:
        if not _ADDRESS.fullmatch(address):
            raise Refusal(f"{where} names the download {address!r}, which is not a plain "
                          f"https://HOST/PATH/FILE")
    if len(sums) != len(addresses):
        raise Refusal(f"{where} names {len(addresses)} downloads and {len(sums)} sha256sums: each "
                      f"download has one")
    for address, sha256 in zip(addresses, sums):
        if not _SHA256.fullmatch(sha256):
            raise Refusal(f"{where} gives {address} the sha256 {sha256!r}, which is not 64 "
                          f"lower-case hexadecimal digits")
    return [Download(address, sha256) for address, sha256 in zip(addresses, sums)]


def _fetched(download: Download, sandbox: Sandbox) -> bytes:
    """The file ``download`` names, fetched by curl in ``sandbox``, with the network.

    Raises Refusal when it cannot be fetched, or is not the file whose sha256 is named.
    """
    ran = subprocess.run(sandbox([*_CURL, download.address], {"PATH": "/usr/bin"}, True),
                         stdin=subprocess.DEVNULL, capture_output=True, check=False,
                         env={"PATH": "/usr/bin"})
    if ran.returncode != 0:
        raise Refusal(f"{download.address} cannot be fetched, exit {ran.returncode}: "
                      f"{ran.stderr.decode('utf-8', 'replace').strip()}")
    sha256 = hashlib.sha256(ran.stdout).hexdigest()
    if sha256 != download.sha256:
        raise Refusal(f"{download.address} is not the file its package names: its sha256 is "
                      f"{sha256}, not {download.sha256}")
    return ran.stdout
