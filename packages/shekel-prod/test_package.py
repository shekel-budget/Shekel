"""Production's package, ``packages/shekel-prod`` (step#5223, task#5418): built as homelab-apply
builds a package, what it installs and as what.

homelab-apply's build (step#5337) unpacks the commit's whole tree into a folder of its own and
runs ``makepkg`` in the package's folder, with the commit's version in ``HOMELAB_APPLY_PKGVER``,
PATH and a home folder of the build's own, and nothing else.  Here the tree is this checkout's
files as a commit of them would hold them, written as ``git archive`` writes a commit: each file
git tracks or would add, a link as a link, and a file 0775 or 0664 by its owner's execute bit.  It
is unpacked under each umask a build might run with, and makepkg runs as the test's own account.

It needs Arch's ``makepkg``, which CI's Ubuntu machines lack.
"""

import hashlib
import io
import os
import re
import stat
import subprocess
import tarfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import pytest

from tests.test_deploy.installed_tree import TREE_FILES, TREE_LINKS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

#: The package's name, its folder's by homelab-apply's convention.
NAME = HERE.name

#: The variable homelab-apply hands a build the commit's version in, which the PKGBUILD's pkgver
#: requires (step#5337's ``packages.VERSION_VARIABLE``).
VERSION_VARIABLE = "HOMELAB_APPLY_PKGVER"

#: The commit the test's builds stand for, and the version homelab-apply gives a package built
#: from it, ``rCOUNT.COMMIT``, the commit whole (ruling#5434).
COMMIT = "0123456789abcdef0123456789abcdef01234567"
VERSION = f"r8641.{COMMIT}"

#: Production's stack, below the root folder (ruling#5292).
STACK = "etc/shekel"

#: Each file and link the package installs from the tree, by its path below the root folder, and
#: its place in the tree.  valkey's folder is :data:`VALKEY`.
FROM_THE_TREE = {
    f"{STACK}/docker-compose.yml": "docker-compose.yml",
    f"{STACK}/docker-compose.override.yml": "deploy/docker-compose.prod.yml",
    f"{STACK}/deploy/shekel-deploy.sh": "deploy/shekel-deploy.sh",
    f"{STACK}/deploy/_shekel_deploy_lib.sh": "deploy/_shekel_deploy_lib.sh",
    f"{STACK}/deploy/_shekel_deploy_refusals.sh": "deploy/_shekel_deploy_refusals.sh",
    f"{STACK}/deploy/_shekel_deploy_run.sh": "deploy/_shekel_deploy_run.sh",
    f"{STACK}/deploy/_shekel_deploy_restore.sh": "deploy/_shekel_deploy_restore.sh",
    f"{STACK}/deploy/shekel-deploy.conf": "deploy/shekel-deploy.conf",
    f"{STACK}/deploy/shekel-deploy-launcher.sh": "deploy/shekel-deploy-launcher.sh",
    f"{STACK}/deploy/shekel-deploy-unchecked.sh": "deploy/shekel-deploy-unchecked.sh",
    f"{STACK}/deploy/shekel-restore.sh": "deploy/shekel-restore.sh",
    f"{STACK}/deploy/postgres/provision_roles.sh": "deploy/postgres/provision_roles.sh",
    f"{STACK}/scripts/_container_lib.sh": "scripts/_container_lib.sh",
    f"{STACK}/scripts/restore.sh": "scripts/restore.sh",
    f"{STACK}/scripts/_backup_lib.sh": "scripts/_backup_lib.sh",
    f"{STACK}/scripts/generate_pg_cert.sh": "scripts/generate_pg_cert.sh",
    f"usr/lib/sysusers.d/{NAME}.conf": f"packages/{NAME}/{NAME}.sysusers",
    f"usr/lib/tmpfiles.d/{NAME}.conf": f"packages/{NAME}/{NAME}.tmpfiles",
}

#: valkey's folder, which compose mounts whole, so the package installs every file it holds, at
#: the same place below the stack.
VALKEY = "deploy/valkey"

#: The commands, each a link to the launcher in the installed tree, which starts the deploy, or
#: by the second name the emergency command, or by the third the restore.
COMMANDS = {
    "usr/local/bin/shekel-deploy": f"/{STACK}/deploy/shekel-deploy-launcher.sh",
    "usr/local/bin/shekel-deploy-unchecked": f"/{STACK}/deploy/shekel-deploy-launcher.sh",
    "usr/local/bin/shekel-restore": f"/{STACK}/deploy/shekel-deploy-launcher.sh",
}

FILE, FOLDER, LINK = "file", "folder", "link"


@dataclass(frozen=True)
class Entry:
    """What a package installs at one path.

    ``content`` is a file's sha256, or a link's target; a folder has none.
    """

    kind: str
    mode: int
    content: str


@dataclass(frozen=True)
class Package:
    """A package makepkg built: what it installs, by its path below the root folder; its own
    files, which pacman reads and does not install, by name; and the owner of every member."""

    entries: dict[str, Entry]
    metadata: dict[str, bytes]
    owners: set[tuple[int, int, str, str]]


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


def _export(names: list[str]) -> bytes:
    """The tar archive ``git archive`` writes of a commit holding ``names`` as the checkout
    holds them."""
    written = io.BytesIO()
    with tarfile.open(fileobj=written, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for name in names:
            path = ROOT / name
            info = tarfile.TarInfo(name)
            if path.is_symlink():
                info.type, info.mode, info.linkname = tarfile.SYMTYPE, 0o777, os.readlink(path)
                archive.addfile(info)
            else:
                content = path.read_bytes()
                info.mode = 0o775 if _executable(path) else 0o664
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content))
    return written.getvalue()


def _read(path: Path) -> Package:
    """The package archive at ``path``."""
    entries: dict[str, Entry] = {}
    metadata: dict[str, bytes] = {}
    owners: set[tuple[int, int, str, str]] = set()
    with tarfile.open(path) as archive:
        for member in archive:
            owners.add((member.uid, member.gid, member.uname, member.gname))
            read = archive.extractfile(member) if member.isreg() else None
            content = read.read() if read else b""
            if member.name.startswith("."):
                metadata[member.name] = content
            elif member.issym():
                entries[member.name] = Entry(LINK, member.mode, member.linkname)
            elif member.isdir():
                entries[member.name] = Entry(FOLDER, member.mode, "")
            else:
                assert member.isreg(), (f"{path} holds {member.name}, which is not a file, "
                                        f"a folder or a link")
                entries[member.name] = Entry(FILE, member.mode,
                                             hashlib.sha256(content).hexdigest())
    return Package(entries, metadata, owners)


def _as_held(path: Path) -> Entry:
    """The file or link at ``path`` in the tree, as a package must install it: a link as a link,
    and a file with the mode git records for it, 0755 or 0644."""
    if path.is_symlink():
        return Entry(LINK, 0o777, os.readlink(path))
    return Entry(FILE, 0o755 if _executable(path) else 0o644,
                 hashlib.sha256(path.read_bytes()).hexdigest())


def _fields(pkginfo: bytes) -> dict[str, list[str]]:
    """The fields of a ``.PKGINFO``, each a list of its values in order."""
    fields: dict[str, list[str]] = {}
    for line in pkginfo.decode("utf-8").splitlines():
        if line and not line.startswith("#"):
            key, _, value = line.partition(" = ")
            fields.setdefault(key, []).append(value)
    return fields


@pytest.fixture(name="built", scope="module", params=[0o022, 0o077],
                ids=["unpacked-umask-022", "unpacked-umask-077"])
def _built(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Package:
    """The package makepkg builds from this checkout's tree, unpacked under the umask the test's
    id names, as homelab-apply builds one."""
    work = tmp_path_factory.mktemp("build")
    tree, made = work / "tree", work / "made"
    tree.mkdir()
    made.mkdir()
    subprocess.run(["/usr/bin/tar", "-x", "-f", "-", "-C", str(tree)], input=_export(_listed()),
                   umask=request.param, check=True)
    ran = subprocess.run(
        ["/usr/bin/makepkg", "--nodeps", "--noconfirm", "--nocolor", "--noprogressbar"],
        cwd=tree / "packages" / NAME, capture_output=True, text=True, check=False,
        env={"PATH": "/usr/bin", "HOME": str(work), "PKGDEST": str(made), "PKGEXT": ".pkg.tar",
             VERSION_VARIABLE: VERSION})
    assert ran.returncode == 0, f"makepkg exited {ran.returncode}:\n{ran.stdout}{ran.stderr}"
    packages = list(made.iterdir())
    assert len(packages) == 1, f"makepkg made {packages}, where homelab-apply takes one package"
    return _read(packages[0])


def test_it_installs_production_files_as_the_tree_holds_them(built: Package) -> None:
    """Each file is the tree's, with the mode git records for it, whatever umask the tree was
    unpacked under; each link is the tree's or a command's; each folder above them is 0755; and
    nothing else is installed."""
    names = _listed()
    sources = FROM_THE_TREE | {f"{STACK}/{name}": name for name in names
                               if name.startswith(f"{VALKEY}/")}
    expected = {path: _as_held(ROOT / source) for path, source in sources.items()}
    expected |= {path: Entry(LINK, 0o777, target) for path, target in COMMANDS.items()}
    for path in list(expected):
        for folder in PurePosixPath(path).parents[:-1]:
            expected[folder.as_posix()] = Entry(FOLDER, 0o755, "")
    assert built.entries == expected


def test_it_is_the_package_the_deploy_checks_at_the_commits_version(built: Package) -> None:
    """Its name is its folder's and the one the deploy asks pacman about, and its version is
    the commit's, which the deploy compares with the image's commit."""
    script = (ROOT / "deploy" / "shekel-deploy.sh").read_text(encoding="utf-8")
    named = re.findall(r'^PRODUCTION_PACKAGE="([^"]*)"$', script, re.MULTILINE)
    fields = _fields(built.metadata[".PKGINFO"])
    assert fields["pkgname"] == [NAME] == named
    assert fields["pkgver"] == [f"{VERSION}-1"]


def test_homelab_apply_refuses_none_of_it(built: Package) -> None:
    """No install script, no ``backup=`` file and every member root's: what homelab-apply
    refuses of a package's own (step#5337).  Its refusals of a mode are the first test's."""
    assert ".INSTALL" not in built.metadata
    assert "backup" not in _fields(built.metadata[".PKGINFO"])
    assert built.owners == {(0, 0, "root", "root")}


def test_the_deploys_behaviour_tests_run_the_layout_it_installs(built: Package) -> None:
    """The tree the deploy's behaviour tests run each deploy from is the deploy as the package
    installs it: each of its files and links at the same place below ``/etc/shekel``, the
    same."""
    tested = {f"{STACK}/{relative.as_posix()}": _as_held(source)
              for relative, source in TREE_FILES.items()}
    tested |= {f"{STACK}/{relative.as_posix()}": Entry(LINK, 0o777, target.as_posix())
               for relative, target in TREE_LINKS.items()}
    assert {path: built.entries.get(path) for path in tested} == tested
