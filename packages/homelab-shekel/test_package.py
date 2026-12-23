"""Production's package, ``packages/homelab-shekel`` (step#5223, task#5418, task#5459): built by
homelab-apply's own build, what it installs and as what.

The package is built as ``shekel-install`` builds one (step#5337, ruling#5413): this checkout's
tree, as a commit of it would hold it, is committed to a throwaway Shekel's ``main``, as a release
puts a commit there; it is fetched with homelab-apply's own sources file, chosen by its
convention (``convention.select``), and built and re-packed by its build (``build.build``), with
homelab-apply's own test doubles (``throwaway.py``): makepkg runs as the test's own account, not
as a throwaway one.  The build refuses what the convention refuses of any package: an install
script, a ``backup=`` file, a member not root's or writable by another account.  This test grades
what production asks of its own: each file, link and mode, the version and name the deploy reads,
and the layout the deploy's behaviour tests run.

The build unpacks the commit with the modes git records whatever umask it is started with, which
the package's ``cp`` relies on, so it is built here under two.  It needs Arch's ``makepkg``, which
CI's tools job installs.
"""

import dataclasses
import hashlib
import os
import re
import shutil
import stat
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

import pytest

from build import FILE, FOLDER, LINK, Built, Entry, Sandbox, build
from convention import UNITS, select
from fetch import Fetched, fetch
from homelab_apply import PRODUCTION, SOURCES
from sources import read_sources
from throwaway import Repository, directly

from tests.test_deploy.installed_tree import TREE_FILES, TREE_LINKS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

#: The package's name, its folder's by homelab-apply's convention.
NAME = HERE.name

#: Production's stack, below the root folder (ruling#5292).
STACK = "etc/shekel"

#: The audit log's nightly cleanup, a service and the timer that starts it (ruling#5827).
CLEANUP = "shekel-audit-cleanup"

#: The sudo rule (ruling#5828), installed 0440 in a folder 0750, the modes Arch's sudo package
#: gives the two: pacman -Qkk finds a package's folder of another mode altered (measured
#: 2026-12-22), and the deploy refuses a package pacman finds altered.
SUDO_RULE = f"etc/sudoers.d/{NAME}"
SUDO_RULE_MODE = 0o440
SUDO_FOLDER_MODE = 0o750

#: What the rule lets its group run without a password: the normal command, homelab-apply's
#: shekel-install, and the build of production's image, by ``""`` with no argument.  The
#: emergency command and the restore, links of other names to the same launcher
#: (:data:`COMMANDS`), ask for the caller's password.
SUDO_COMMANDS = {"/usr/local/bin/shekel-deploy", "/usr/bin/shekel-install",
                 '/usr/local/bin/shekel-build ""'}

#: The build of production's image (step#4380): its command, its unit, and the folder of its
#: programs, each with its place in the tree.
BUILD = "usr/local/bin/shekel-build"
BUILD_UNIT = f"{UNITS}/shekel-build.service"
BUILD_LIB = f"usr/lib/{NAME}"
BUILD_MODULES = {
    f"{BUILD_LIB}/{name}.py": f"{folder}/{name}.py" for folder, names in {
        "forge/app-image": ("shekel_build", "remove_old_builds", "builds", "engine",
                            "image_archive"),
        "forge/host": ("fetch", "mirror", "refusal", "sources", "terminal")}.items()
    for name in names}

#: Each file and link the package installs from the tree, by its path below the root folder, and
#: its place in the tree.  valkey's folder is :data:`VALKEY`.
FROM_THE_TREE = {
    f"{STACK}/docker-compose.yml": "docker-compose.yml",
    f"{STACK}/docker-compose.override.yml": "deploy/docker-compose.prod.yml",
    f"{STACK}/deploy/shekel-deploy.sh": "deploy/shekel-deploy.sh",
    f"{STACK}/deploy/_shekel_deploy_lib.sh": "deploy/_shekel_deploy_lib.sh",
    f"{STACK}/deploy/_shekel_deploy_refusals.sh": "deploy/_shekel_deploy_refusals.sh",
    f"{STACK}/deploy/_shekel_deploy_run.sh": "deploy/_shekel_deploy_run.sh",
    f"{STACK}/deploy/_shekel_deploy_major.sh": "deploy/_shekel_deploy_major.sh",
    f"{STACK}/deploy/_shekel_deploy_restore.sh": "deploy/_shekel_deploy_restore.sh",
    f"{STACK}/deploy/shekel-deploy.conf": "deploy/shekel-deploy.conf",
    f"{STACK}/deploy/shekel-deploy-launcher.sh": "deploy/shekel-deploy-launcher.sh",
    f"{STACK}/deploy/shekel-deploy-unchecked.sh": "deploy/shekel-deploy-unchecked.sh",
    f"{STACK}/deploy/shekel-restore.sh": "deploy/shekel-restore.sh",
    f"{STACK}/deploy/shekel-restore-unchecked.sh": "deploy/shekel-restore-unchecked.sh",
    f"{STACK}/deploy/postgres/provision_roles.sh": "deploy/postgres/provision_roles.sh",
    f"{STACK}/scripts/_container_lib.sh": "scripts/_container_lib.sh",
    f"{STACK}/scripts/restore.sh": "scripts/restore.sh",
    f"{STACK}/scripts/_backup_lib.sh": "scripts/_backup_lib.sh",
    f"{STACK}/scripts/generate_pg_cert.sh": "scripts/generate_pg_cert.sh",
    f"usr/lib/sysusers.d/{NAME}.conf": f"packages/{NAME}/{NAME}.sysusers",
    f"usr/lib/tmpfiles.d/{NAME}.conf": f"packages/{NAME}/{NAME}.tmpfiles",
    f"{UNITS}/{CLEANUP}.service": f"packages/{NAME}/{CLEANUP}.service",
    f"{UNITS}/{CLEANUP}.timer": f"packages/{NAME}/{CLEANUP}.timer",
    BUILD: "forge/app-image/shekel-build.sh",
    BUILD_UNIT: "forge/app-image/shekel-build.service",
} | BUILD_MODULES

#: valkey's folder, which compose mounts whole, so the package installs every file it holds, at
#: the same place below the stack.
VALKEY = "deploy/valkey"

#: The commands, each a link to the launcher in the installed tree, which starts the deploy, or
#: by the second name the emergency command, by the third the restore, or by the fourth the
#: restore asking no record.
COMMANDS = {
    "usr/local/bin/shekel-deploy": f"/{STACK}/deploy/shekel-deploy-launcher.sh",
    "usr/local/bin/shekel-deploy-unchecked": f"/{STACK}/deploy/shekel-deploy-launcher.sh",
    "usr/local/bin/shekel-restore": f"/{STACK}/deploy/shekel-deploy-launcher.sh",
    "usr/local/bin/shekel-restore-unchecked": f"/{STACK}/deploy/shekel-deploy-launcher.sh",
}

#: The units the package enables, each by its own link in a target's folder, as homelab-apply's
#: convention says, by what the link points to.
ENABLED = {f"{UNITS}/timers.target.wants/{CLEANUP}.timer": f"../{CLEANUP}.timer"}

#: An entry as the test compares it: its kind, its mode in octal, and a file's sha256 or a link's
#: target, so that a difference reads in a line rather than as a whole file's bytes.
Seen = tuple[str, str, str]


@dataclasses.dataclass(frozen=True)
class Released:
    """This checkout's tree as a commit of a throwaway Shekel's ``main``, fetched as
    shekel-install fetches one, and the number of commits in its history."""

    fetched: Fetched
    count: int


def _listed() -> list[str]:
    """Each path a commit of this checkout would hold: every file and link git tracks or would
    add, but those deleted from the checkout."""
    listed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        check=True, capture_output=True).stdout.decode()
    return sorted({name for name in listed.split("\0") if name and os.path.lexists(ROOT / name)})


def _executable(path: Path) -> bool:
    """Whether git records the file at ``path`` executable: its owner may execute it."""
    return bool(path.stat().st_mode & stat.S_IXUSR)


def _seen(entry: Entry) -> Seen:
    """``entry``, a package's, as the test compares it."""
    if entry.kind == LINK:
        return entry.kind, oct(entry.mode), entry.content.decode("utf-8")
    return entry.kind, oct(entry.mode), hashlib.sha256(entry.content).hexdigest()


def _as_held(path: Path) -> Seen:
    """The file or link at ``path`` in the tree, as a package must install it: a link as a link,
    and a file with the mode git records for it, 0755 or 0644."""
    if path.is_symlink():
        return _seen(Entry(LINK, 0o777, os.readlink(path).encode("utf-8")))
    return _seen(Entry(FILE, 0o755 if _executable(path) else 0o644, path.read_bytes()))


def _fields(package: Built) -> dict[str, list[str]]:
    """The fields of the ``.PKGINFO`` of the archive pacman installs, ``package``'s, each a list
    of its values in order."""
    with tarfile.open(package.path) as archive:
        read = archive.extractfile(".PKGINFO")
        assert read is not None, f"{package.path} holds no .PKGINFO file"
        pkginfo = read.read().decode("utf-8")
    fields: dict[str, list[str]] = {}
    for line in pkginfo.splitlines():
        if line and not line.startswith("#"):
            key, _, value = line.partition(" = ")
            fields.setdefault(key, []).append(value)
    return fields


def _under(umask: int) -> Sandbox:
    """The build run as the test's own account (``throwaway.directly``), under ``umask``."""
    def sandbox(command: list[str], environment: dict[str, str]) -> list[str]:
        """The command line that runs a build's ``command``, with ``environment`` alone, under
        the umask."""
        return ["/bin/sh", "-c", f'umask {umask:03o} && exec "$@"', "sh",
                *directly(command, environment)]
    return sandbox


@pytest.fixture(name="released", scope="module")
def _released(tmp_path_factory: pytest.TempPathFactory) -> Released:
    """This checkout's tree, committed to a throwaway Shekel's ``main`` and fetched with this
    tree's sources file: ``main`` takes the commit, and ``dev``, made before it, does not."""
    folder = tmp_path_factory.mktemp("released")
    shekel = Repository(folder / "remote" / "shekel", "main")
    # dev, which the sources file names too, before the commit: main alone takes it.
    shekel.git("branch", "dev")
    for name in _listed():
        original, copy = ROOT / name, shekel.path / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        if original.is_symlink():
            copy.symlink_to(os.readlink(original))
        else:
            shutil.copy(original, copy)
    # --force: a file git tracks may match the tree's own .gitignore.
    shekel.git("add", "--all", "--force")
    shekel.git("commit", "--quiet", "--message", "this checkout's tree")
    commit = shekel.git("rev-parse", "HEAD").strip()
    # This tree's sources file, Shekel's source alone as shekel-install reads it, but fetching from
    # the throwaway repository.
    sources = [dataclasses.replace(source, url=str(shekel.path))
               for source in read_sources(SOURCES) if source.name == PRODUCTION[0]]
    fetched = fetch(sources, commit, folder / "mirrors")
    assert select(fetched).chosen == [NAME]
    return Released(fetched, int(shekel.git("rev-list", "--count", commit)))


@pytest.fixture(name="built", scope="module", params=[0o022, 0o077],
                ids=["started-umask-022", "started-umask-077"])
def _built(request: pytest.FixtureRequest, released: Released,
           tmp_path_factory: pytest.TempPathFactory) -> Built:
    """The package homelab-apply builds from the commit and re-packs, the build run under the
    umask the test's id names."""
    folder = tmp_path_factory.mktemp("built")
    return build(released.fetched, [NAME], folder, _under(request.param))[0]


def test_it_installs_production_files_as_the_tree_holds_them(built: Built) -> None:
    """Each file is the tree's, with the mode git records for it, whatever umask the build was
    started with, but the sudo rule, 0440; each link is the tree's, a command's or an enabled
    unit's; each folder above them is 0755, but the sudo rule's, 0750; and nothing else is
    installed."""
    sources = FROM_THE_TREE | {f"{STACK}/{name}": name for name in _listed()
                               if name.startswith(f"{VALKEY}/")}
    expected = {path: _as_held(ROOT / source) for path, source in sources.items()}
    expected[SUDO_RULE] = _seen(Entry(FILE, SUDO_RULE_MODE,
                                      (HERE / f"{NAME}.sudoers").read_bytes()))
    expected |= {path: _seen(Entry(LINK, 0o777, target.encode("utf-8")))
                 for path, target in COMMANDS.items() | ENABLED.items()}
    for path in list(expected):
        for folder in PurePosixPath(path).parents[:-1]:
            expected[folder.as_posix()] = _seen(Entry(FOLDER, 0o755, b""))
    expected[PurePosixPath(SUDO_RULE).parent.as_posix()] = _seen(
        Entry(FOLDER, SUDO_FOLDER_MODE, b""))
    assert {path: _seen(entry) for path, entry in built.entries.items()} == expected


def test_it_is_the_package_the_deploy_checks_at_the_commits_version(
        built: Built, released: Released) -> None:
    """Its name is its folder's and the one the deploy asks pacman about, and its version is
    ``rCOUNT.COMMIT``, the commit whole, which the deploy compares with the image's commit."""
    script = (ROOT / "deploy" / "shekel-deploy.sh").read_text(encoding="utf-8")
    named = re.findall(r'^PRODUCTION_PACKAGE="([^"]*)"$', script, re.MULTILINE)
    fields = _fields(built)
    assert fields["pkgname"] == [built.name] == [NAME] == named
    assert fields["pkgver"] == [f"r{released.count}.{released.fetched.commit}-1"]


def test_the_deploys_behaviour_tests_run_the_layout_it_installs(built: Built) -> None:
    """The tree the deploy's behaviour tests run each deploy from is the deploy as the package
    installs it: each of its files and links at the same place below ``/etc/shekel``, the
    same."""
    tested = {f"{STACK}/{relative.as_posix()}": _as_held(source)
              for relative, source in TREE_FILES.items()}
    tested |= {f"{STACK}/{relative.as_posix()}": _seen(Entry(LINK, 0o777,
                                                             target.as_posix().encode("utf-8")))
               for relative, target in TREE_LINKS.items()}
    installed = {path: _seen(entry) for path, entry in built.entries.items()}
    assert {path: installed.get(path) for path in tested} == tested


def test_the_sudo_rule_parses_and_lets_its_group_run_what_a_release_needs_alone(
        built: Built, tmp_path: Path) -> None:
    """The rule as installed parses (a rule sudo cannot parse refuses every sudo on the host), is
    for a group the package makes, and runs without a password only the normal command,
    shekel-install and the build of the image with no argument: never the emergency command or the
    restore (ruling#5828)."""
    rule = built.entries[SUDO_RULE].content
    visudo = shutil.which("visudo")
    assert visudo is not None, "visudo is not installed: the sudo rule cannot be checked"
    copy = tmp_path / "rule"
    copy.write_bytes(rule)
    checked = subprocess.run([visudo, "-c", "-f", str(copy)],
                             capture_output=True, text=True, check=False)
    assert checked.returncode == 0, checked.stdout + checked.stderr

    lines = [line for line in rule.decode("utf-8").splitlines()
             if line.strip() and not line.startswith("#")]
    assert len(lines) == 1, lines
    matched = re.fullmatch(r"%(\S+) ALL=\(root\) NOPASSWD: (.*)", lines[0])
    assert matched is not None, lines[0]
    group, commands = matched.groups()
    made = built.entries[f"usr/lib/sysusers.d/{NAME}.conf"].content.decode("utf-8")
    assert f"g {group} -" in made.splitlines()
    named = set(commands.split(", "))
    assert named == SUDO_COMMANDS
    # Of the launcher's four links, the package's, the rule names the normal command alone.
    assert {f"/{path}" for path in COMMANDS} & named == {"/usr/local/bin/shekel-deploy"}


def test_the_audit_cleanup_runs_from_the_stack_the_deploy_runs(built: Built) -> None:
    """The cleanup's service runs compose in the stack's folder, the one the package installs the
    stack in and the deploy runs compose in by default; its timer, which the package enables
    itself, has no [Install] that ``systemctl enable`` could add a second link by (ruling#5827)."""
    service = built.entries[f"{UNITS}/{CLEANUP}.service"].content.decode("utf-8")
    script = (ROOT / "deploy" / "shekel-deploy.sh").read_text(encoding="utf-8")
    deploys_in = re.findall(r'^SHEKEL_DIR="\$\{SHEKEL_DIR:-([^}]*)\}"$', script, re.MULTILINE)
    assert re.findall(r"^WorkingDirectory=(.*)$", service, re.MULTILINE) == [f"/{STACK}"] \
        == deploys_in
    timer = built.entries[f"{UNITS}/{CLEANUP}.timer"].content.decode("utf-8")
    assert "[Install]" not in [line.strip() for line in timer.splitlines()]


def test_the_builds_programs_import_what_the_package_installs_and_no_other(
        built: Built, tmp_path: Path) -> None:
    """The build and the removal of old builds, imported as root's python runs them from the
    folder the package installs, import every module in it and miss none: homelab-apply's are
    copies there, not that package's own files (step#4380)."""
    for path in BUILD_MODULES:
        (tmp_path / Path(path).name).write_bytes(built.entries[path].content)
    asked = ("import sys; sys.path.insert(0, sys.argv[1]); "
             "import shekel_build, remove_old_builds; "
             "print(*sorted(module.__file__ for module in list(sys.modules.values()) "
             "if (getattr(module, '__file__', None) or '').startswith(sys.argv[1])), sep='\\n')")
    ran = subprocess.run(["/usr/bin/python3", "-EsB", "-c", asked, str(tmp_path)], check=True,
                         capture_output=True, text=True, env={"PATH": "/usr/bin"})
    assert ran.stdout.splitlines() == sorted(str(tmp_path / Path(path).name)
                                             for path in BUILD_MODULES)


def test_the_builds_unit_runs_what_the_package_installs(built: Built) -> None:
    """Each program of the package's that the build's unit runs is there, executable; old builds
    are removed under the lock a deploy holds, and a removal that is refused fails no build; the
    command the sudo rule names starts that unit; and nothing enables it, so only that command
    does."""
    unit = built.entries[BUILD_UNIT].content.decode("utf-8")
    run = re.findall(rf"^Exec\w+=.*?(/{BUILD_LIB}/\S+)", unit, re.MULTILINE)
    assert run == [f"/{BUILD_LIB}/shekel_build.py", f"/{BUILD_LIB}/remove_old_builds.py"]
    assert {built.entries[path.lstrip("/")].mode for path in run} == {0o755}
    assert (f"ExecStartPost=-/usr/bin/homelab-apply-hold /{BUILD_LIB}/remove_old_builds.py"
            in unit.splitlines())
    command = built.entries[BUILD].content.decode("utf-8")
    assert command.rstrip().endswith(f" {PurePosixPath(BUILD_UNIT).name}")
    assert "[Install]" not in unit.splitlines()
