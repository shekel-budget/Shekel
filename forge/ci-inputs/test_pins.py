"""The reader of a commit's inputs, over a small commit whose every pin is known by hand, over the
same commit with one pin spoiled, and over this tree, whose workflows and compose file are read a
second way.
"""

import itertools
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from pins import Pin, PinError, read_pins
from publishers import TLS_PUBLISHERS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HUB = "https://registry-1.docker.io/v2"
PYPI = "https://files.pythonhosted.org/packages"
# The one wheel of five a job can run, by both names its platform goes by.
COMPILED = f"{PYPI}/compiled-1-cp314-cp314-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"


def _sha256(digit: str) -> str:
    """A sha256 of one digit repeated, as the lock and an image spell it."""
    return f"sha256:{digit * 64}"


# A commit of every form the reader takes.  Its test database script fails if it is ever run.
SMALL = {
    "uv.lock": f"""
version = 1
[manifest]
build-constraints = [{{ name = "wheel", specifier = "==1", hashes = ["{_sha256('1')}"] }}]
[[package]]
name = "this-project"
source = {{ virtual = "." }}
[[package]]
name = "compiled"
source = {{ registry = "https://pypi.org/simple" }}
sdist = {{ url = "{PYPI}/compiled.tar.gz", hash = "{_sha256('9')}" }}
wheels = [
    {{ url = "{PYPI}/compiled-1-cp314-cp314-macosx_11_0_x86_64.whl", hash = "{_sha256('9')}" }},
    {{ url = "{PYPI}/compiled-1-cp314-cp314-linux_aarch64.whl", hash = "{_sha256('9')}" }},
    {{ url = "{COMPILED}", hash = "{_sha256('2')}" }},
    {{ url = "{PYPI}/compiled-1-cp314-cp314-musllinux_1_2_x86_64.whl", hash = "{_sha256('9')}" }},
    {{ url = "{PYPI}/compiled-1-cp314-cp314-win_amd64.whl", hash = "{_sha256('9')}" }},
]
[[package]]
name = "pure"
source = {{ registry = "https://pypi.org/simple" }}
sdist = {{ url = "{PYPI}/pure.tar.gz", hash = "{_sha256('9')}" }}
wheels = [{{ url = "{PYPI}/pure-1%2Bb-py2.py3-none-any.whl", hash = "{_sha256('3')}" }}]
[[package]]
name = "source-only"
source = {{ registry = "https://pypi.org/simple" }}
sdist = {{ url = "{PYPI}/source_only.tar.gz", hash = "{_sha256('4')}" }}
""",
    ".python-version": "3.14\n",
    "Dockerfile": f"""# FROM a comment
FROM ghcr.io/astral-sh/uv:1.2@{_sha256('a')} AS uv
FROM python:3.14-slim@{_sha256('b')} AS builder
RUN --mount=type=secret,id=proxy,env=http_proxy \\
    --network=default apt-get update \\
    # apt-get install commented
    && apt-get upgrade -y openssl \\

    && apt-get install -y --no-install-recommends \\
        libpq-dev g++ \\
    && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /uv
FROM builder
run apt-get update; apt-get install -y libpq5
""",
    "docker-compose.yml": f"""services:
  db:
    # image: postgres:17
    image: postgres:18-alpine@{_sha256('c')}
  app:
    image: &app-image ${{APP:-ghcr.io/acme/app:latest}}
  deploy:
    image: *app-image
  store:
    image: valkey/valkey:9@{_sha256('d')}
""",
    "scripts/build_test_db_image.py": f"""raise RuntimeError("the commit's code was run")
_BASE_IMAGE = (
    "postgres:18-alpine@sha256:"
    "{'e' * 64}"
)
""",
    ".github/workflows/ci.yml": f"""jobs:
  one:
    steps:
      # uses: acme/commented@v1
      - uses: acme/first@{'1' * 40} # v1.0.0
      - name: Ours
        uses: $/.github/actions/ours
      - uses: ./.github/actions/ours
""",
    ".github/actions/ours/action.yml": f"""runs:
  steps:
    - uses: acme/first@{'1' * 40}
    - uses: acme/second/part@{'2' * 40}
""",
    "forge/ci-inputs/tools.txt": f"""# A comment.

tool {'5' * 64} https://github.com/acme/tool/releases/download/@1/tool
""",
}
SMALL_PINS = [
    Pin("debian", "install -y --no-install-recommends libpq-dev g++", _sha256("b")),
    Pin("debian", "install -y libpq5", _sha256("b")),
    Pin("debian", "upgrade -y openssl", _sha256("b")),
    Pin("file", COMPILED, _sha256("2")),
    Pin("file", f"{PYPI}/pure-1%2Bb-py2.py3-none-any.whl", _sha256("3")),
    Pin("file", f"{PYPI}/source_only.tar.gz", _sha256("4")),
    Pin("file", "https://github.com/acme/tool/releases/download/@1/tool", _sha256("5")),
    Pin("git", "https://github.com/acme/first", "1" * 40),
    Pin("git", "https://github.com/acme/second", "2" * 40),
    Pin("image", f"https://ghcr.io/v2/astral-sh/uv/manifests/{_sha256('a')}", _sha256("a")),
    Pin("image", f"{HUB}/library/postgres/manifests/{_sha256('c')}", _sha256("c")),
    Pin("image", f"{HUB}/library/postgres/manifests/{_sha256('e')}", _sha256("e")),
    Pin("image", f"{HUB}/library/python/manifests/{_sha256('b')}", _sha256("b")),
    Pin("image", f"{HUB}/valkey/valkey/manifests/{_sha256('d')}", _sha256("d")),
    Pin("index", "https://pypi.org/simple/wheel/", _sha256("1")),
    Pin("python", "3.14", _sha256("a")),
]


def commit_all(repository: Path) -> None:
    """Commit everything in the folder ``repository``, made a repository if it is none."""
    for command in (["init", "--quiet"], ["add", "--all", "--force"],
                    ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c",
                     "commit.gpgsign=false", "commit", "--quiet", "--message", "inputs"]):
        subprocess.run(["git", "-C", repository, *command], check=True)


@pytest.fixture(name="small")
def _small(tmp_path: Path) -> Path:
    """A repository whose files are SMALL, not committed yet."""
    for name, text in SMALL.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


class TestASmallCommit:
    """Every form an input takes, against a list written by hand."""

    def test_each_input_is_read_once_with_its_address_and_fingerprint(self, small: Path) -> None:
        """The whole list: files for this platform, no comment, nothing of the commit's own."""
        commit_all(small)
        assert read_pins(small, "HEAD") == SMALL_PINS

    def test_the_commit_is_read_and_not_the_folder(self, small: Path) -> None:
        """A bare repository, as the filler holds it, has no folder of files at all."""
        commit_all(small)
        for name in SMALL:
            (small / name).write_text("changed since", encoding="utf-8")
        assert read_pins(small / ".git", "HEAD") == SMALL_PINS

    def test_the_command_prints_a_line_for_each(self, small: Path) -> None:
        """Kind, address and fingerprint, by the Python and the flags a unit runs it with."""
        commit_all(small)
        ran = self._run(small, "HEAD")
        assert (ran.returncode, ran.stderr) == (0, "")
        assert ran.stdout.splitlines() == [
            f"{pin.kind} {pin.address} {pin.fingerprint}" for pin in SMALL_PINS]

    def test_the_command_says_why_and_prints_nothing_when_it_refuses(self, small: Path) -> None:
        """A commit that is not there, and one whose list would be short."""
        (small / ".python-version").unlink()
        commit_all(small)
        for commit, why in (("--nowhere", "Needed a single revision"),
                            ("HEAD", "'.python-version' does not exist")):
            ran = self._run(small, commit)
            assert (ran.returncode, ran.stdout) == (1, "")
            assert ran.stderr.startswith("pins: git ") and why in ran.stderr

    @staticmethod
    def _run(repository: Path, commit: str) -> subprocess.CompletedProcess[str]:
        """Run pins.py on ``commit``."""
        return subprocess.run([sys.executable, "-EsB", HERE / "pins.py", repository, commit],
                              check=False, capture_output=True, text=True, timeout=60)


class TestWhatIsRefused:
    """One pin spoiled in each place an input is named."""

    @pytest.mark.parametrize("path, pinned, spoiled, why", [
        ("uv.lock", f', hash = "{_sha256("3")}"', "", "any.whl has no sha256: ''"),
        ("uv.lock", _sha256("1"), "md5:11", "wheel/ has no sha256: 'md5:11'"),
        ("uv.lock", f"{PYPI}/source_only", "https://example.com/source_only", "at no publisher"),
        ("uv.lock", f"{PYPI}/source_only", "http://pypi.org/source_only", "at no publisher"),
        ("uv.lock", f'sdist = {{ url = "{PYPI}/source_only.tar.gz", hash = "{_sha256("4")}" }}',
         "", "source-only has no file for 64-bit Linux"),
        ("uv.lock", "version = 1\n", "<<<<<<< HEAD\n", "cannot be read: TOMLDecodeError: "),
        ("uv.lock", "[manifest]", "[other]", "cannot be read: KeyError: 'manifest'"),
        ("uv.lock", f', hashes = ["{_sha256("1")}"]', "", "cannot be read: KeyError: 'hashes'"),
        ("uv.lock", "version = 1\n", f"deep = {'[' * 100_000}", "cannot be read: RecursionError"),
        ("Dockerfile", f"slim@{_sha256('b')}", "slim", "image python:3.14-slim is not pinned"),
        ("Dockerfile", "FROM builder", "FROM", "cannot be read: IndexError: "),
        ("Dockerfile", "--from=uv", "--from=nginx:latest", "image nginx:latest is not pinned"),
        ("Dockerfile", "COPY --from=uv", "RUN --mount=type=bind,from=nginx,target=/n cp",
         "image nginx is not pinned"),
        ("Dockerfile", "COPY --from=uv /uv", "ADD --chmod=755 https://example.com/uv",
         "downloads a file"),
        ("Dockerfile", "# FROM a comment", "# syntax=docker/dockerfile:1",
         "image docker/dockerfile:1 is not pinned"),
        ("Dockerfile", "# FROM a comment", "# escape=\\\n# Syntax = docker/dockerfile:1",
         "image docker/dockerfile:1 is not pinned"),
        ("Dockerfile", "FROM python", "FROM --platform=linux/amd64 python",
         "image --platform=linux/amd64 is not pinned"),
        ("Dockerfile", "python:3.14-slim", "quay.io/acme/python:3", "quay.io/v2/acme/python"),
        ("Dockerfile", "ghcr.io/astral-sh/uv", "ghcr.io/acme/uv", "astral-sh/uv 0 times"),
        ("Dockerfile", "install -y libpq5", "install -y -o DPkg::Pre-Invoke=true libpq5",
         "'apt-get install -y -o DPkg::Pre-Invoke=true libpq5' is no form of apt-get"),
        ("Dockerfile", "install -y libpq5", "install -y ./libpq5.deb", "is no form of apt-get"),
        ("Dockerfile", "install -y libpq5", "-y install libpq5", "is no form of apt-get"),
        ("Dockerfile", "; apt-get install", "; apt install", "'apt install -y libpq5' is no form"),
        ("Dockerfile", "; apt-get install -y libpq5", " && sh -c 'apt-get install -y libpq5'",
         "is no form of apt-get"),
        ("Dockerfile", "run apt-get update;", "RUN <<EOF\n", "'apt-get install -y libpq5' is no"),
        ("Dockerfile", "FROM builder", "FROM uv", "runs on an image other than"),
        ("Dockerfile", "FROM builder", "FROM scratch", "runs on an image other than"),
        ("docker-compose.yml", f"alpine@{_sha256('c')}", "alpine",
         "image postgres:18-alpine is not pinned"),
        ("docker-compose.yml", "image: valkey", "image:\n      valkey", "image  is not pinned"),
        ("docker-compose.yml", "*app-image", "*other", "image *other is not pinned"),
        ("docker-compose.yml", "&app-image ", "", "image *app-image is not pinned"),
        ("scripts/build_test_db_image.py", "e" * 64, "e" * 63, "is not pinned by digest"),
        ("scripts/build_test_db_image.py", "_BASE_IMAGE", "_OTHER_IMAGE", "assigns no constant"),
        ("scripts/build_test_db_image.py", "raise ", "raise raise ", "not Python"),
        ("scripts/build_test_db_image.py", "raise ", f"{'-' * 100_000}1\nraise ",
         "cannot be read: MemoryError"),
        (".github/workflows/ci.yml", "1" * 40, "v1", "action acme/first@v1 is not pinned"),
        (".github/actions/ours/action.yml", "acme/second/part", "docker://acme/second",
         "is not pinned by commit"),
        (".python-version", "3.14", "pypy", "'pypy' is no version of Python"),
        ("forge/ci-inputs/tools.txt", f"{'5' * 64} ", "", "not a tool's name, sha256 and"),
        ("forge/ci-inputs/tools.txt", "5" * 64, "5" * 63, "has no sha256"),
    ])
    def test_a_spoiled_pin_is_refused_and_its_file_named(
        self, small: Path, path: str, pinned: str, spoiled: str, why: str,
    ) -> None:
        """One input that cannot be checked refuses the commit, whatever else is sound."""
        text = (small / path).read_text(encoding="utf-8")
        assert text.count(pinned) == 1, "the case spoils the one place it means to"
        (small / path).write_text(text.replace(pinned, spoiled), encoding="utf-8")
        commit_all(small)
        with pytest.raises(PinError, match=re.escape(why)) as refused:
            read_pins(small, "HEAD")
        assert str(refused.value).startswith((f"{path}: ", "Dockerfile: "))


    def test_a_file_that_is_no_text_is_refused_and_named(self, small: Path) -> None:
        """git holds any bytes, and no more of them than needed are said."""
        (small / "Dockerfile").write_bytes(b"FROM \xff" + b"x" * 1000)
        commit_all(small)
        with pytest.raises(PinError, match="^Dockerfile: cannot be read: Unicode") as refused:
            read_pins(small, "HEAD")
        assert len(str(refused.value)) < 200

    def test_an_image_that_files_are_taken_from_is_read(self, small: Path) -> None:
        """By its digest, as one a stage is built from; a stage, by its name or its number, and a
        command's own words are none.
        """
        text = (small / "Dockerfile").read_text(encoding="utf-8")
        (small / "Dockerfile").write_text(
            f"{text}COPY --from=acme/files@{_sha256('6')} /a /a\n"
            f"RUN --mount=type=bind,from=acme/more@{_sha256('7')},target=/m cp /m/a /b\n"
            "COPY --chown=1:1 --from=0 /a /c\nRUN tool --from=elsewhere ,from=elsewhere\n",
            encoding="utf-8")
        commit_all(small)
        assert set(read_pins(small, "HEAD")) - set(SMALL_PINS) == {
            Pin("image", f"{HUB}/acme/files/manifests/{_sha256('6')}", _sha256("6")),
            Pin("image", f"{HUB}/acme/more/manifests/{_sha256('7')}", _sha256("7"))}


class TestThisTree:
    """The files CI reads in this checkout, as they are on disk."""

    @pytest.fixture(name="pins", scope="class")
    @classmethod
    def _pins(cls, tmp_path_factory: pytest.TempPathFactory) -> list[Pin]:
        """This tree's pins, read from a commit of its files as they are on disk."""
        copy = tmp_path_factory.mktemp("tree")
        for name in SMALL:
            (copy / name).parent.mkdir(parents=True, exist_ok=True)
            if not name.startswith(".github/"):
                shutil.copy(ROOT / name, copy / name)
        shutil.copytree(ROOT / ".github", copy / ".github", dirs_exist_ok=True)
        commit_all(copy)
        return read_pins(copy, "HEAD")

    @staticmethod
    def _used(node: object) -> set[str]:
        """Every ``uses:`` value anywhere under ``node``, a parsed YAML file."""
        if isinstance(node, list):
            return set().union(*map(TestThisTree._used, node))
        if not isinstance(node, dict):
            return set()
        own = {node["uses"]} if isinstance(node.get("uses"), str) else set()
        return own.union(*map(TestThisTree._used, node.values()))

    def test_every_input_is_pinned_and_at_a_publisher(self, pins: list[Pin]) -> None:
        """No input here lacks a fingerprint, so CI's sealed machines can be given each."""
        assert {pin.kind for pin in pins} == {"debian", "file", "git", "image", "index",
                                                 "python"}
        for pin in pins:
            if pin.kind not in ("debian", "python"):
                assert pin.address.split("/")[2] in TLS_PUBLISHERS, pin

    def test_the_actions_are_those_a_yaml_parser_finds(self, pins: list[Pin]) -> None:
        """No ``uses:`` is spelled in a way the reader passes over."""
        used: set[str] = set()
        for path in (ROOT / ".github").rglob("*.y*ml"):
            used |= self._used(yaml.safe_load(path.read_text(encoding="utf-8")))
        found = {f"{pin.address.removeprefix('https://github.com/')}@{pin.fingerprint}"
                 for pin in pins if pin.kind == "git"}
        assert found == {name for name in used if not name.startswith("$/")}

    def test_the_apt_steps_are_those_a_shell_reader_finds(self, pins: list[Pin]) -> None:
        """No package the Dockerfile installs is spelled in a way the reader passes over."""
        text = (ROOT / "Dockerfile").read_text("utf-8").replace("\\\n", "")
        words = iter(shlex.split(text, comments=True))
        found = []
        for word in words:
            if word == "apt-get":
                found.append(" ".join(itertools.takewhile(lambda word: word != "&&", words)))
        steps = {pin.address for pin in pins if pin.kind == "debian"}
        assert steps == set(found) - {"update"} and len(steps) > 1

    def test_the_images_are_those_a_yaml_parser_and_the_dockerfile_give(
        self, pins: list[Pin],
    ) -> None:
        """No service's image is spelled in a way the reader passes over."""
        services = yaml.safe_load((ROOT / "docker-compose.yml").read_text("utf-8"))["services"]
        images = {service["image"] for service in services.values()} - {services["app"]["image"]}
        images |= set(re.findall(r"^FROM (\S+)", (ROOT / "Dockerfile").read_text("utf-8"), re.M))
        digests = {image.rpartition("@")[2] for image in images}
        found = {pin.fingerprint for pin in pins if pin.kind == "image"}
        assert digests < found and len(found - digests) == 1, "the tests' database is the one more"
