"""The files a commit's packages download, which homelab-apply fetches before the build, since the
build has no network.

A package names each in the file ``downloads`` of its folder, a line each: a list in the commit's
tree, and a name in it, such as ``forge/ci-inputs/tools.txt gitleaks``.  In the list, one line
begins with the name, and it is the pin: ``NAME SHA256 ADDRESS``.  So a pin the repository keeps
for another use too, as CI's tools are, is written once.  An empty line, and one that begins
``#``, says nothing.

Root reads both as text, from its mirror, and runs nothing of the commit's to learn them.  So an
address holds what whoever wrote the commit put in it, never what code of theirs read on this host.
Only once every pin is read is any file fetched (``_fetched``): by ``curl``, as a throwaway account
with the network, given one address and nothing else of the commit's.  Root checks each file's
sha256, and hands it to the build by its name (``build.py``).
"""

import hashlib
import re
import subprocess
from dataclasses import dataclass

from convention import FOLDER
from fetch import Fetched
from refusal import Refusal
from sandbox import Sandbox

_FILE = "downloads"

# A line of a package's ``downloads``: a list's path, and a name in it, by which the build is given
# the file, so it is a plain file's name.
_NAMED = re.compile(r"([A-Za-z0-9._/-]+) ([A-Za-z0-9][A-Za-z0-9._+-]*)")

# A list's line for a name.  The address is ``https``, a host, perhaps a port, and a path that ends
# in a file's name: no login, no query, no fragment and nothing curl would read as a pattern.
_PIN = re.compile(r"\S+ (?P<sha256>[0-9a-f]{64}) (?P<address>https://[A-Za-z0-9.-]+(?::[0-9]+)?/"
                  r"(?:[A-Za-z0-9._~%@+=,-]+/)*[A-Za-z0-9][A-Za-z0-9._+-]*)")

# curl, which reads no settings file, fails on an HTTP error, follows a redirect, but to https
# alone, and stops at a size far above any file a package names: root holds the whole answer in
# memory, on the machine production runs on.
_CURL = ("/usr/bin/curl", "--disable", "--fail", "--silent", "--show-error", "--location",
         "--proto", "=https", "--max-filesize", "100M")


@dataclass(frozen=True)
class Pin:
    """A file a package downloads: the ``address`` it is fetched from, and its ``sha256``."""

    address: str
    sha256: str


def downloaded(fetched: Fetched, packages: list[str], sandbox: Sandbox) -> dict[str, bytes]:
    """The files ``packages``, of ``fetched``'s commit, download, each fetched in ``sandbox``, by
    its package and its name, ``PACKAGE/NAME``.

    Raises Refusal when one is named otherwise than the module says, before any is fetched, and
    when one cannot be fetched or is not the file named.
    """
    pinned = {package: _pinned(fetched, package) for package in packages}
    for package, pins in pinned.items():
        for pin in pins.values():
            print(f"{package} downloads {pin.address}, sha256 {pin.sha256}", flush=True)
    return {f"{package}/{name}": _fetched(pin, sandbox)
            for package, pins in pinned.items() for name, pin in pins.items()}


def _pinned(fetched: Fetched, package: str) -> dict[str, Pin]:
    """What ``package``, of ``fetched``'s commit, downloads, by name, in order: nothing when its
    folder has no ``downloads``.

    Raises Refusal when a line is not a list's path and a name, or names one a second time.
    """
    where = f"{FOLDER}/{package}/{_FILE}"
    if not fetched.mirror.output("ls-tree", "--name-only", fetched.commit, "--", where):
        return {}
    pinned: dict[str, Pin] = {}
    for line in _lines(fetched, where):
        if not line or line.startswith("#"):
            continue
        if not (named := _NAMED.fullmatch(line)):
            raise Refusal(f"{where} holds the line {line!r}, which is not a list's path and a "
                          f"name in it")
        listed, name = named.groups()
        if name in pinned:
            raise Refusal(f"{where} names {name} twice")
        pinned[name] = _pin(fetched, where, listed, name)
    return pinned


def _pin(fetched: Fetched, where: str, listed: str, name: str) -> Pin:
    """The pin of ``name`` in the list ``listed`` of ``fetched``'s commit, which the file ``where``
    names it by.

    Raises Refusal unless the list has one line for the name, ``NAME SHA256 ADDRESS``, whose
    address is a plain ``https`` one.
    """
    lines = [line for line in _lines(fetched, listed) if line.partition(" ")[0] == name]
    if len(lines) != 1:
        raise Refusal(f"{where} names {name} in {listed}, which has {len(lines)} lines for it, "
                      f"not one")
    if not (pin := _PIN.fullmatch(lines[0])):
        raise Refusal(f"{where} names {name} in {listed}, whose line for it, {lines[0]!r}, is not "
                      f"its name, a sha256 of 64 lower-case hexadecimal digits and a plain "
                      f"https://HOST/PATH/FILE")
    return Pin(pin["address"], pin["sha256"])


def _lines(fetched: Fetched, path: str) -> list[str]:
    """The lines of the file ``path`` of ``fetched``'s commit.

    Raises Refusal, quoting git, when the commit has no such file.
    """
    return fetched.mirror.output("cat-file", "blob", f"{fetched.commit}:{path}").split("\n")


def _fetched(pin: Pin, sandbox: Sandbox) -> bytes:
    """The file ``pin`` names, fetched by curl in ``sandbox``, with the network.

    Raises Refusal when it cannot be fetched, or is not the file whose sha256 is named.
    """
    ran = subprocess.run(sandbox([*_CURL, pin.address], {"PATH": "/usr/bin"}, True),
                         stdin=subprocess.DEVNULL, capture_output=True, check=False,
                         env={"PATH": "/usr/bin"})
    if ran.returncode != 0:
        raise Refusal(f"{pin.address} cannot be fetched, exit {ran.returncode}: "
                      f"{ran.stderr.decode('utf-8', 'replace').strip()}")
    sha256 = hashlib.sha256(ran.stdout).hexdigest()
    if sha256 != pin.sha256:
        raise Refusal(f"{pin.address} is not the file its package names: its sha256 is {sha256}, "
                      f"not {pin.sha256}")
    return ran.stdout
