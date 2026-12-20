#!/usr/bin/env python3
"""Reads what one commit's CI jobs download, each with the fingerprint the commit pins it by.

CI's job machines reach no internet, so the filler fetches each pushed commit's inputs beforehand
(ruling plan#4715), and this is how it learns what they are.  The commit's files are read from git
as data: none is checked out and none of its code runs.

- ``uv.lock``: each package's files that can suit a job, and the build tools it lets a source
  build use;
- ``.python-version`` and the Dockerfile's uv, which together say which Python a job installs;
- the images the Dockerfile builds from, the ones ``docker-compose.yml`` runs, which the tests run
  too, and the one ``scripts/build_test_db_image.py`` bakes the tests' database into;
- each action the workflows and this repository's own actions use;
- ``forge/ci-inputs/tools.txt``, the tools installed as downloaded binaries;
- the Dockerfile's ``apt-get`` steps, whose packages no commit pins: Debian signs them, and
  ``debian.py`` works out which they are.

An input with no fingerprint, or from a site that is none of ``publishers.py``'s, is refused, and
so is a file or a line that cannot be read: one passed over would surface as a job refused its
input.  What a command downloads itself, in a RUN, a workflow's step or a test, is not looked for.

Usage: pins.py REPOSITORY COMMIT, which prints each input's kind, address and fingerprint.
"""

import ast
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from publishers import TLS_PUBLISHERS

_LOCK = "uv.lock"
_PYTHON_VERSION = ".python-version"
_DOCKERFILE = "Dockerfile"
_COMPOSE = "docker-compose.yml"
_TEST_DATABASE = "scripts/build_test_db_image.py"
_TEST_DATABASE_BASE = "_BASE_IMAGE"
_WORKFLOWS = ".github"
_TOOLS = "forge/ci-inputs/tools.txt"

# The compose service that names the app's own image, which CI builds.  Another service runs it too
# by an alias of the anchor it is given there.
_APP_SERVICE = "app"
# Astral's own image of uv.  The filler runs the uv in it to learn which Python that uv installs,
# so the Dockerfile may take its uv from no other.
UV_IMAGE = "https://ghcr.io/v2/astral-sh/uv/manifests/"
# Docker's own image of Python.  The filler runs the apt and the Python in it to learn what an
# ``apt-get`` step downloads, so the Dockerfile may run one on no other.
PYTHON_IMAGE = "https://registry-1.docker.io/v2/library/python/manifests/"

_SHA256 = re.compile(r"sha256:[0-9a-f]{64}")
_IMAGE = re.compile(r"(?P<name>[a-z0-9._/-]+)(?::[\w.-]+)?@(?P<digest>sha256:[0-9a-f]{64})")
_ACTION = re.compile(r"(?P<repository>[\w.-]+/[\w.-]+)(?:/[\w./-]+)?@(?P<commit>[0-9a-f]{40})")
_SERVICE = re.compile(r"  (?P<name>[\w-]+):")
_ANCHOR = re.compile(r"&(?P<name>[\w-]+) ")
# The image that reads a Dockerfile in BuildKit's place, which its first lines may name.
_SYNTAX = re.compile(r"(?:#\s*\w+\s*=.*\n)*?#\s*syntax\s*=\s*(?P<image>\S+)", re.IGNORECASE)
# An instruction's own flags, BuildKit's, which come before the rest: for a RUN a secret mounted
# for a step's downloads (the Dockerfile's), say, or the step's network.
_FLAGS = re.compile(r"(?:--\S+\s+)*")
# The stage or the image that a COPY's flag, or a RUN's mount, takes files from.
_TAKEN_FROM = re.compile(r"(?:^--|[=,])from=(?P<source>[^\s,]+)", re.IGNORECASE)
_WEB_ADDRESS = re.compile(r"\w+://")
# Where one command of a RUN ends and the next begins.
_NEXT_COMMAND = re.compile(r"[;&|]+")
_RUNS_APT = re.compile(r"apt-get|(?<![\w./-])apt(?![\w./-])")
# The forms of it that are read.  Any other option could have the filler's own apt run a program.
_APT_STEP = re.compile(r"apt-get (?:update|(?P<step>(?:upgrade|install)"
                       r"(?: -y| --no-install-recommends| [a-z0-9][a-z0-9.+-]*)+))")


# What a reader raises over a file that is not in the form it takes, whatever that file holds.
MALFORMED = (ValueError, LookupError, TypeError, AttributeError, RecursionError, MemoryError)


class PinError(ValueError):
    """An input that cannot be fetched by its pin: which file names it, and what is wrong."""


@dataclass(frozen=True, order=True)
class Pin:
    """One input: its kind, its public address and the fingerprint the commit pins it by.

    - ``file``: the address's own bytes, by their sha256;
    - ``index``: a build tool's wheel, by its sha256.  Only the tool's page on PyPI gives the
      wheel's address, so the address here is the page's;
    - ``image``: an image's manifest at its registry, by its digest;
    - ``git``: a repository, by the commit wanted of it;
    - ``python``: the Python a job's uv installs.  Only that uv knows its address and its sha256,
      so the address here is the version asked for, and the fingerprint is the digest of the image
      that uv comes from;
    - ``debian``: the packages an ``apt-get`` step downloads.  The address is the step as the
      Dockerfile spells it, and the fingerprint is the digest of the image it runs on.
    """

    kind: str
    address: str
    fingerprint: str


class Commit:
    """One commit of a git repository, whose files are read and never checked out."""

    def __init__(self, repository: Path, name: str) -> None:
        """The commit ``name`` names in ``repository``; PinError when it names none."""
        self._repository = repository
        self._id = self._git("rev-parse", "--verify", "--end-of-options", f"{name}^{{commit}}")

    def text(self, path: str) -> str:
        """The file at ``path``."""
        return self._git("cat-file", "blob", f"{self._id}:{path}")

    def yaml_files(self, folder: str) -> list[str]:
        """The path of each YAML file under ``folder``."""
        listed = self._git("ls-tree", "-r", "--name-only", self._id, "--", f"{folder}/")
        return [path for path in listed.splitlines() if path.endswith((".yml", ".yaml"))]

    def _git(self, *arguments: str) -> str:
        """What git prints for ``arguments``; PinError, quoting git, when it fails."""
        ran = subprocess.run(["git", "-C", self._repository, *arguments], check=False,
                             capture_output=True, text=True, encoding="utf-8")
        if ran.returncode != 0:
            raise PinError(f"git {' '.join(arguments)}: {ran.stderr.strip()}")
        return ran.stdout.strip()


def read_pins(repository: Path, commit: str) -> list[Pin]:
    """Every input ``commit``'s CI jobs download, each once, in order.

    Raises PinError when one has no fingerprint, comes from a site that is no publisher of CI's
    inputs, or cannot be read.
    """
    tree = Commit(repository, commit)
    built = _read(tree, _DOCKERFILE, _dockerfile)
    pins = [
        *_read(tree, _LOCK, _locked),
        *built,
        *_read(tree, _PYTHON_VERSION, partial(_python, built)),
        *_read(tree, _COMPOSE, _compose_images),
        *_read(tree, _TEST_DATABASE, _test_database_image),
        *_read(tree, _TOOLS, _tools),
    ]
    for path in tree.yaml_files(_WORKFLOWS):
        pins += _read(tree, path, partial(_actions, path))
    return sorted(set(pins))


def _read(tree: Commit, path: str, reader: Callable[[str], Iterable[Pin]]) -> list[Pin]:
    """What ``reader`` finds in the file at ``path``; PinError, naming it, when it holds anything
    the reader does not take.
    """
    try:
        return list(reader(tree.text(path)))
    except PinError:
        raise
    except MALFORMED as error:
        raise PinError(f"{path}: cannot be read: {type(error).__name__}: {error}") from error


def _pin(where: str, kind: str, address: str, fingerprint: str) -> Pin:
    """The input at ``address``, which the file ``where`` names; PinError when no publisher's."""
    asked = urlsplit(address)
    if asked.scheme != "https" or asked.netloc not in TLS_PUBLISHERS:
        raise PinError(f"{where}: {address} is at no publisher of CI's inputs (publishers.py)")
    if kind != "git" and _SHA256.fullmatch(fingerprint) is None:
        raise PinError(f"{where}: {address} has no sha256: {fingerprint!r}")
    return Pin(kind, address, fingerprint)


# -- the lock -----------------------------------------------------------------


def _locked(text: str) -> Iterator[Pin]:
    """The files of ``uv.lock`` a job or an image build may install, and its build tools.

    The lock copies the build tools from pyproject.toml's ``build-constraint-dependencies``, and
    ``uv sync --locked`` refuses a lock whose copy is out of date.  It names each by the sha256 of
    its file, whose address only the tool's page on PyPI gives.
    """
    lock = tomllib.loads(text)
    for tool in lock["manifest"]["build-constraints"]:
        for sha256 in tool["hashes"]:
            yield _pin(_LOCK, "index", f"https://pypi.org/simple/{tool['name']}/", sha256)
    for package in lock["package"]:
        if "virtual" in package["source"]:
            continue  # This project, which is never built or fetched.
        files = [wheel for wheel in package.get("wheels", []) if _suits(wheel["url"])]
        if not files and "sdist" in package:
            files = [package["sdist"]]
        if not files:
            raise PinError(f"{_LOCK}: {package['name']} has no file for 64-bit Linux")
        for file in files:
            yield _pin(_LOCK, "file", file["url"], file.get("hash", ""))


def _suits(address: str) -> bool:
    """Whether the wheel at ``address`` runs on a job's platform, 64-bit Linux with glibc.

    Read from the last of the parts its name ends with, which lists its platforms.  The part naming
    Python's version is not read: uv picks among these, and a few it passes over cost little.
    """
    platforms = address.removesuffix(".whl").rpartition("-")[2].split(".")
    return any(platform == "any" or (platform.startswith(("manylinux", "linux"))
                                     and platform.endswith("_x86_64")) for platform in platforms)


# -- the images, and the Python of uv's -----------------------------------------


def _image(where: str, reference: str) -> Pin:
    """The image ``reference`` names, as Docker finds it; PinError when it has no digest."""
    named = _IMAGE.fullmatch(reference)
    if named is None:
        raise PinError(f"{where}: the image {reference} is not pinned by digest")
    host, _, repository = named["name"].partition("/")
    if "." not in host:  # Docker Hub's, whose own images are under library/.
        host, repository = "registry-1.docker.io", named["name"]
        if "/" not in repository:
            repository = f"library/{repository}"
    digest = named["digest"]
    return _pin(where, "image", f"https://{host}/v2/{repository}/manifests/{digest}", digest)


def _dockerfile(text: str) -> Iterator[Pin]:
    """The images the Dockerfile's stages are built from or take files from, its own earlier stages
    left out, the one that reads it when it names one, and the steps in each stage that download
    Debian's packages.
    """
    if reads := _SYNTAX.match(text):
        yield _image(_DOCKERFILE, reads["image"])
    # What each stage stands on: an image, or nothing.
    stages: dict[str, Pin | None] = {"scratch": None}
    base = None
    for instruction in _instructions(text):
        words = instruction.split()
        if words[0].upper() != "FROM":
            flags = _FLAGS.match(instruction.partition(" ")[2])[0].split()
            taken = [found["source"] for flag in flags for found in _TAKEN_FROM.finditer(flag)]
            for source in taken:
                if source not in stages and not source.isdigit():
                    yield _image(_DOCKERFILE, source)
            if words[0].upper() == "ADD" and _WEB_ADDRESS.search(instruction):
                raise PinError(f"{_DOCKERFILE}: {instruction!r} downloads a file, which no reader "
                               "here takes")
            yield from _apt_steps(instruction, base)
            continue
        if words[1] in stages:
            base = stages[words[1]]
        else:
            base = _image(_DOCKERFILE, words[1])
            yield base
        if len(words) == 4:
            stages[words[3]] = base


def _instructions(text: str) -> list[str]:
    """Each instruction of a Dockerfile on one line, its comments left out."""
    lines = [line.strip() for line in text.splitlines()]
    written = "\n".join(line for line in lines if line and not line.startswith("#"))
    return written.replace("\\\n", " ").splitlines()


def _apt_steps(instruction: str, base: Pin | None) -> Iterator[Pin]:
    """The steps of one instruction that download Debian's packages onto the image ``base``.

    An ``apt-get update`` is none: the lists it downloads are fetched whatever the steps are.
    """
    keyword, _, commands = instruction.partition(" ")
    runs = keyword.upper() == "RUN"
    if runs:
        commands = commands[_FLAGS.match(commands).end():]
    for command in _NEXT_COMMAND.split(commands if runs else instruction):
        if _RUNS_APT.search(command) is None:
            continue
        read = _APT_STEP.fullmatch(" ".join(command.split())) if runs else None
        if read is None:
            raise PinError(f"{_DOCKERFILE}: {command.strip()!r} is no form of apt-get that is "
                           "read: a RUN's update, or its upgrade or install of packages by name, "
                           "with no option but -y and --no-install-recommends")
        if base is None or not base.address.startswith(PYTHON_IMAGE):
            raise PinError(f"{_DOCKERFILE}: {command.strip()!r} runs on an image other than "
                           "Docker's own of Python, whose apt alone the filler runs")
        if read["step"]:
            yield Pin("debian", read["step"], base.fingerprint)


def _python(built: list[Pin], version: str) -> Iterator[Pin]:
    """The Python that the uv among the images ``built`` from installs for ``version``."""
    uvs = [pin.fingerprint for pin in built if pin.address.startswith(UV_IMAGE)]
    if len(uvs) != 1:
        raise PinError(f"{_DOCKERFILE}: takes uv from ghcr.io/astral-sh/uv {len(uvs)} times, not "
                       "once, so which Python a job installs is not known")
    if re.fullmatch(r"\d+\.\d+(\.\d+)?", version) is None:
        raise PinError(f"{_PYTHON_VERSION}: {version!r} is no version of Python")
    yield Pin("python", version, uvs[0])


def _compose_images(text: str) -> Iterator[Pin]:
    """The images docker-compose.yml's services run, less the app's own, whichever runs it."""
    service, apps_alias = "", None
    for line in text.splitlines():
        if named := _SERVICE.fullmatch(line):
            service = named["name"]
        elif line.strip().startswith("image:"):
            image = line.partition(":")[2].strip()
            if service == _APP_SERVICE:
                if anchor := _ANCHOR.match(image):
                    apps_alias = f"*{anchor['name']}"
            elif image != apps_alias:
                yield _image(_COMPOSE, image)


def _test_database_image(text: str) -> Iterator[Pin]:
    """The image the tests' database is baked from: the script's one constant of that name."""
    try:
        statements = ast.parse(text).body
    except SyntaxError as error:
        raise PinError(f"{_TEST_DATABASE}: not Python: {error}") from error
    for statement in statements:
        if (isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Constant)
                and ast.unparse(statement.targets[0]) == _TEST_DATABASE_BASE):
            yield _image(_TEST_DATABASE, str(statement.value.value))
            return
    raise PinError(f"{_TEST_DATABASE}: assigns no constant to {_TEST_DATABASE_BASE}")


# -- the actions and the tools --------------------------------------------------


def _actions(path: str, text: str) -> Iterator[Pin]:
    """The actions the YAML file at ``path`` uses, this repository's own left out."""
    for line in text.splitlines():
        key, _, value = line.strip().removeprefix("- ").partition(":")
        if key != "uses":
            continue
        used = value.partition(" #")[0].strip()
        if used.startswith(("$/", "./")):
            continue
        named = _ACTION.fullmatch(used)
        if named is None:
            raise PinError(f"{path}: the action {used} is not pinned by commit")
        yield _pin(path, "git", f"https://github.com/{named['repository']}", named["commit"])


def _tools(text: str) -> Iterator[Pin]:
    """The tools ``tools.txt`` lists; ``install-tools.sh`` reads the same lines."""
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        words = line.split()
        if len(words) != 3:
            raise PinError(f"{_TOOLS}: not a tool's name, sha256 and address: {line}")
        _, sha256, address = words
        yield _pin(_TOOLS, "file", address, f"sha256:{sha256}")


def main() -> None:
    """Print the pins of the commit the command line names."""
    if len(sys.argv) != 3:
        sys.exit(f"usage: {sys.argv[0]} REPOSITORY COMMIT")
    try:
        pins = read_pins(Path(sys.argv[1]), sys.argv[2])
    except PinError as error:
        sys.exit(f"pins: {error}")
    for pin in pins:
        print(pin.kind, pin.address, pin.fingerprint)


if __name__ == "__main__":
    main()
