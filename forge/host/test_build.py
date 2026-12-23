"""homelab-apply's build: every package of a commit, built and re-packed, and each refusal.

The build runs ``makepkg`` as the test's own account (``throwaway.directly``) in place of the
throwaway account ``systemd-run`` makes, which only root can start.
"""

import gzip
import hashlib
import io
import subprocess
import tarfile
from pathlib import Path

import pytest

from build import FILE, FOLDER, LINK, Entry
from convention import VERSION_VARIABLE, version
from fetch import fetch
from machine import Machine
from refusal import Refusal
from sandbox import Sandbox
from sources import Source
from throwaway import BOTH, Build, Repository, building, directly, pkgbuild


def _pacman(machine: Machine, *arguments: str) -> str:
    """What the throwaway ``machine``'s pacman prints for ``arguments``, which only read: its
    database is its own, where this host's may hold none (Ubuntu's pacman, in CI)."""
    return subprocess.run([*machine.commands.pacman, *arguments], check=True,
                          capture_output=True, text=True,
                          env={"PATH": "/usr/bin", "LC_ALL": "C"}).stdout


def _member(path: Path, name: str) -> bytes:
    """The bytes of the file ``name`` in the package archive at ``path``."""
    with tarfile.open(path) as archive:
        read = archive.extractfile(name)
        assert read is not None
        return read.read()


def test_each_package_is_built_with_the_commits_version(
        built: Build, shekel: Repository, sources: list[Source], tmp_path: Path,
        machine: Machine) -> None:
    """Each folder under packages is built, at the commit's version, with the files it installs."""
    alpha, beta = built(BOTH)
    commit = shekel.git("rev-parse", "HEAD").strip()
    pkgver = version(fetch(sources, commit, tmp_path / "mirrors").mirror, commit)
    assert [alpha.name, beta.name] == ["alpha", "beta"]
    assert {path: entry for path, entry in alpha.entries.items() if entry.kind != FOLDER} == {
        "usr/lib/alpha/run": Entry(FILE, 0o755, b"echo alpha\n"),
        "usr/lib/alpha/link": Entry(LINK, 0o777, b"run"),
        "usr/lib/systemd/system/alpha.service": Entry(FILE, 0o644, b"[Service]\n")}
    assert alpha.entries["usr/lib/alpha"] == Entry(FOLDER, 0o755, b"")
    assert beta.entries["etc/beta.conf"] == Entry(FILE, 0o644, b"beta = 1\n")
    assert _pacman(machine, "-Qp", str(alpha.path)) == f"alpha {pkgver}-1\n"


def test_pacman_reads_the_repacked_package_as_root_read_it(
        built: Build, machine: Machine) -> None:
    """The archive pacman installs lists each entry root read, its .MTREE each file's sha256."""
    alpha = built(BOTH)[0]
    # It lists each path under the machine's root folder.
    assert {line.removeprefix(str(machine.root)) for line in _pacman(
        machine, "-Qlpq", str(alpha.path)).splitlines()} == {
        f"/{path}/" if entry.kind == FOLDER else f"/{path}"
        for path, entry in alpha.entries.items()}
    mtree = gzip.decompress(_member(alpha.path, ".MTREE")).decode()
    for path, entry in alpha.entries.items():
        if entry.kind == FILE:
            assert f"sha256digest={hashlib.sha256(entry.content).hexdigest()}" in next(
                line for line in mtree.splitlines() if line.startswith(f"./{path} "))
    with tarfile.open(alpha.path) as archive:
        assert {(member.uid, member.gid, member.uname, member.gname)
                for member in archive} == {(0, 0, "root", "root")}


def test_every_package_is_built_though_only_one_changed(
        built: Build, machine: Machine) -> None:
    """A commit that changes beta alone builds alpha too, so its apply makes all match."""
    first = built(BOTH)
    second = built({"packages/beta/beta.conf": "beta = 2\n"})
    assert [package.name for package in second] == ["alpha", "beta"]
    assert second[0].entries == first[0].entries
    assert second[1].entries["etc/beta.conf"].content == b"beta = 2\n"
    assert _pacman(machine, "-Qp", str(first[0].path)) != _pacman(machine, "-Qp",
                                                                 str(second[0].path))


def test_a_commit_with_no_packages_builds_nothing(built: Build) -> None:
    """With no packages folder there is no build to run."""
    def unrun(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
        """A sandbox that fails the test when a build is run."""
        raise AssertionError(f"a build ran: {command} {environment} {network}")
    assert not built({"README": "no packages\n"}, unrun)


def test_a_failed_build_is_refused_with_its_log(built: Build) -> None:
    """A package() that fails refuses the apply, quoting makepkg."""
    with pytest.raises(Refusal, match=r"(?s)the build of [0-9a-f]{40}'s packages failed, exit "
                                      r"\d+:\n.*A failure occurred in package\(\)"):
        built({"packages/alpha/PKGBUILD": pkgbuild("alpha", "false")})


@pytest.mark.parametrize("body", ["true", "exit 1"], ids=["built", "failed"])
def test_a_build_leaves_no_folder_of_its_own(built: Build, tmp_path: Path, body: str) -> None:
    """The folder the build unpacks the commit in goes when the build ends, built or failed.  An
    apply's build has a /tmp of its own, which goes with its unit; a test's shares this
    machine's, where the folders a day's tests left filled it (2026-12-23)."""
    made_in = tmp_path / "made-in"
    made_in.mkdir()

    def sandbox(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
        """The command line that runs ``command`` as the test, its new folders in ``made_in``."""
        return directly(command, environment | {"TMPDIR": str(made_in)}, network)

    files = {"packages/alpha/PKGBUILD": pkgbuild("alpha", f"touch {tmp_path}/ran; {body}")}
    try:
        built(files, sandbox)
    except Refusal:
        assert body == "exit 1"
    else:
        assert body == "true"
    assert (tmp_path / "ran").exists()
    assert not list(made_in.iterdir())


@pytest.mark.parametrize(("files", "refused"), [
    ({"packages/alpha/PKGBUILD": pkgbuild("beta", "true")},
     r"packages/alpha is named \['beta'\], not alpha"),
    ({"packages/alpha/PKGBUILD": pkgbuild("alpha", "true").replace(
        '"${HOMELAB_APPLY_PKGVER:?homelab-apply builds this package}"', "1.0")},
     r"packages/alpha has the version \['1.0-1'\], not r\d+\.[0-9a-f]{40}-1"),
    ({"packages/alpha/PKGBUILD": pkgbuild("alpha", "true", "install=alpha.install"),
      "packages/alpha/alpha.install": "post_install() { true; }\n"},
     "packages/alpha has an install script"),
    ({"packages/alpha/PKGBUILD": pkgbuild(
        "alpha", 'install -Dm644 /dev/null "$pkgdir/etc/alpha.conf"', "backup=(etc/alpha.conf)")},
     r"packages/alpha lists backup= files, \['etc/alpha.conf'\]"),
    ({"packages/alpha/PKGBUILD": pkgbuild(
        "alpha", 'install -Dm644 /dev/null "$pkgdir/etc/alpha.conf"\n'
                 'chown 1000:1000 "$pkgdir/etc/alpha.conf"')},
     r"makes etc/alpha.conf belong to .*\(1000:1000\): a package's files are root's"),
    ({"packages/alpha/PKGBUILD": pkgbuild("alpha", "true", "conflicts=(gamma)")},
     r"packages/alpha's \.PKGINFO gives conflict: root writes again only"),
    ({"packages/alpha/PKGBUILD": pkgbuild("alpha", "true", "provides=(gamma)")},
     r"packages/alpha's \.PKGINFO gives provides: root writes again only"),
    ({"packages/alpha/PKGBUILD": pkgbuild("alpha", "true", "replaces=(gamma)")},
     r"packages/alpha's \.PKGINFO gives replaces: root writes again only"),
    ({"packages/alpha/PKGBUILD": pkgbuild(
        "alpha", 'install -d "$pkgdir/etc"\nmkfifo "$pkgdir/etc/alpha"')},
     "holds etc/alpha, which is not a file, a folder or a link"),
    ({"packages/alpha/PKGBUILD": pkgbuild(
        "alpha", 'install -Dm644 /dev/null "$pkgdir/etc/alpha"\n'
                 'ln "$pkgdir/etc/alpha" "$pkgdir/etc/beta"')},
     "holds etc/beta, which is not a file, a folder or a link"),
])
def test_a_package_breaking_the_convention_is_refused(
        built: Build, files: dict[str, str], refused: str) -> None:
    """A package misnamed or misversioned, with an install script, a backup= file or a field
    pacman acts on out of the diff's sight, an entry not root's, or one neither file, folder nor
    link, is refused."""
    with pytest.raises(Refusal, match=refused):
        built(files)


@pytest.mark.parametrize("mode", ["0775", "0757", "4755", "2755", "1755"])
def test_an_entry_another_account_could_write_or_that_is_setuid_is_refused(
        built: Build, mode: str) -> None:
    """Writable by its group or by others, setuid, setgid or sticky: refused."""
    with pytest.raises(Refusal, match=f"gives usr/lib/alpha the mode {mode}: no account but root"):
        built({"packages/alpha/PKGBUILD": pkgbuild(
            "alpha", f'install -d "$pkgdir/usr/lib/alpha"\nchmod {mode} "$pkgdir/usr/lib/alpha"')})


def _tar(members: list[tuple[tarfile.TarInfo, bytes]]) -> bytes:
    """A tar archive of ``members``, each with a file's bytes."""
    written = io.BytesIO()
    with tarfile.open(fileobj=written, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for info, content in members:
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content) if info.isreg() else None)
    return written.getvalue()


def _info(name: str, kind: bytes = tarfile.REGTYPE) -> tarfile.TarInfo:
    """A root-owned member ``name`` of ``kind``, mode 0644."""
    info = tarfile.TarInfo(name)
    info.type, info.mode, info.uname, info.gname = kind, 0o644, "root", "root"
    return info


def _package(*paths: str) -> bytes:
    """A package of alpha, with a .PKGINFO for any version, holding a file at each of ``paths``."""
    pkginfo = b"pkgname = alpha\npkgver = r1.000000000000-1\n"
    return _tar([(_info(".PKGINFO"), pkginfo), *((_info(path), b"") for path in paths)])


def _output(packages: dict[str, bytes]) -> bytes:
    """A build's output, as tar writes the script's folder: each of ``packages`` at its path."""
    folders = [_info(".", tarfile.DIRTYPE), _info("./alpha", tarfile.DIRTYPE)]
    return _tar([*((folder, b"") for folder in folders),
                 *((_info(f"./{path}"), content) for path, content in packages.items())])


@pytest.mark.parametrize(("output", "refused"), [
    (b"not a tar archive", "the build's output is not a tar archive"),
    (_output({}), "the build made no package for alpha"),
    (_output({"alpha/one.pkg.tar": b"", "alpha/two.pkg.tar": b""}),
     "the build of packages/alpha made more than one package"),
    (_output({"alpha/alpha.pkg.tar": b"", "beta/beta.pkg.tar": b""}),
     "holds './beta/beta.pkg.tar', which is not the package of a folder it built"),
    (_output({"alpha.pkg.tar": b""}),
     "holds './alpha.pkg.tar', which is not the package of a folder it built"),
    (_output({"alpha/alpha.pkg.tar.zst": b"\x28\xb5\x2f\xfd"}),
     "packages/alpha is not a tar archive"),
    (_output({"alpha/alpha.pkg.tar": _package("/etc/alpha")}),
     "holds '/etc/alpha', which is not a plain relative path"),
    (_output({"alpha/alpha.pkg.tar": _package("etc/../alpha")}),
     "holds 'etc/../alpha', which is not a plain relative path"),
    (_output({"alpha/alpha.pkg.tar": _package("etc/alpha", "etc/alpha")}),
     "holds 'etc/alpha' twice"),
    (_output({"alpha/alpha.pkg.tar": _package(".config/alpha")}),
     "holds '.config/alpha': a package's own files are"),
    (_output({"alpha/alpha.pkg.tar": _tar([(_info("etc/alpha"), b"")])}),
     "packages/alpha has no .PKGINFO"),
])
def test_a_build_output_root_did_not_ask_for_is_refused(
        built: Build, tmp_path: Path, output: bytes, refused: str) -> None:
    """Whatever the build sends back, root takes only one plain package for each folder."""
    crafted = tmp_path / "output"
    crafted.write_bytes(output)

    def crafting(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
        """A build that sends back ``output``, whatever it is asked."""
        del command, environment, network
        return ["/usr/bin/cat", str(crafted)]
    with pytest.raises(Refusal, match=refused):
        built({"packages/alpha/PKGBUILD": pkgbuild("alpha", "true")}, building(crafting))


def _sending(crafted: Path, fields: bytes) -> Sandbox:
    """A build that sends back, whatever it is asked, a package of alpha at the commit's version
    whose .PKGINFO gives ``fields`` too, written to ``crafted``."""
    def crafting(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
        """Write the package to ``crafted``; the command that sends it back."""
        del command, network
        pkginfo = f"pkgname = alpha\npkgver = {environment[VERSION_VARIABLE]}-1\n".encode()
        package = _tar([(_info(".PKGINFO"), pkginfo + fields), (_info("etc/alpha"), b"")])
        crafted.write_bytes(_output({"alpha/alpha.pkg.tar": package}))
        return ["/usr/bin/cat", str(crafted)]
    return building(crafting)


@pytest.mark.parametrize(("fields", "refused"), [
    # libalpm reads a key up to a NUL: pacman would install this package as zeta 999-1.
    (b"pkgname\0x = zeta\npkgver\0 = 999-1\n",
     r"holds the line b'pkgname\\x00x = zeta', which is neither a comment nor KEY = VALUE"),
    (b"backup\0 = etc/alpha\n", r"holds the line b'backup\\x00 = etc/alpha'"),
    (b"pkgdesc = \xe2\x9c\x93\n", r"holds the line b'pkgdesc = \\xe2\\x9c\\x93'"),
    (b"pkgdesc = a\r\n", r"holds the line b'pkgdesc = a\\r'"),
    (b"pkgdesc=a\n", r"holds the line b'pkgdesc=a'"),
    (b"color = red\n", r"\.PKGINFO gives color: root writes again only pkgdesc, url, arch, "
                       r"license, depend"),
    (b"arch = any\narch = x86_64\n", r"\.PKGINFO gives arch more than once"),
    (b"pkgbase = beta\n", r"has the base \['beta'\], not alpha"),
])
def test_a_pkginfo_pacman_could_read_otherwise_is_refused(
        built: Build, tmp_path: Path, fields: bytes, refused: str) -> None:
    """A .PKGINFO line that is not KEY = VALUE in printable ASCII, a field root does not write
    again, one given twice that pacman keeps once, or another base, is refused."""
    with pytest.raises(Refusal, match=refused):
        built({"packages/alpha/PKGBUILD": pkgbuild("alpha", "true")},
              _sending(tmp_path / "output", fields))


def test_pacman_reads_the_pkginfo_root_wrote(built: Build, machine: Machine) -> None:
    """The .PKGINFO pacman installs is root's: the package's name, version, description,
    licence, dependencies and the bytes of its files, and nothing else of the build's; its
    .BUILDINFO is dropped."""
    alpha = built({"packages/alpha/PKGBUILD": pkgbuild(
        "alpha", 'install -d "$pkgdir/etc"\nhead -c 3000 /dev/zero > "$pkgdir/etc/alpha"',
        "url=https://example.invalid\nlicense=(MIT)\ndepends=(gamma 'delta>=2')\n"
        "optdepends=('epsilon: a test')")})[0]
    with tarfile.open(alpha.path) as archive:
        assert ".BUILDINFO" not in archive.getnames()
        date = archive.getmember(".PKGINFO").mtime
    pkgver = _pacman(machine, "-Qp", str(alpha.path)).split()[1]
    assert _member(alpha.path, ".PKGINFO").decode() == (
        f"pkgname = alpha\npkgbase = alpha\npkgver = {pkgver}\nbuilddate = {date}\nsize = 3000\n"
        f"pkgdesc = a test\nurl = https://example.invalid\narch = any\nlicense = MIT\n"
        f"depend = gamma\ndepend = delta>=2\n")
    read = _pacman(machine, "-Qip", str(alpha.path)).splitlines()
    assert "Depends On      : gamma  delta>=2" in read
    assert "Optional Deps   : None" in read
    assert "Installed Size  : 2.93 KiB" in read


def test_root_writes_the_size_and_date_itself(built: Build, tmp_path: Path) -> None:
    """Whatever size, build date and packager the build's .PKGINFO gives, root's says the bytes
    of the package's files and the date the archive's entries carry, and names no packager."""
    alpha = built({"packages/alpha/PKGBUILD": pkgbuild("alpha", "true")},
                  _sending(tmp_path / "output",
                           b"size = 999999\nbuilddate = 1\npackager = someone\n"))[0]
    with tarfile.open(alpha.path) as archive:
        date = archive.getmember("etc/alpha").mtime
    pkginfo = _member(alpha.path, ".PKGINFO").decode().splitlines()
    assert [line for line in pkginfo if line.startswith(("size", "builddate", "packager"))] == [
        f"builddate = {date}", "size = 0"]


def test_the_repack_carries_nothing_root_did_not_read(built: Build, tmp_path: Path) -> None:
    """A file capability or an ACL the build gives a file is not in the archive pacman installs.

    pacman would set either, and the diff, showing a file's mode and content, could show neither.
    """
    crafted = tmp_path / "output"

    def crafting(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
        """A build that gives its one program a file capability and an ACL."""
        del command, network
        program = _info("usr/bin/alpha")
        program.mode = 0o755
        program.pax_headers = {"SCHILY.xattr.security.capability": "cap_setuid",
                               "SCHILY.acl.access": "user:1000:rwx"}
        pkginfo = f"pkgname = alpha\npkgver = {environment[VERSION_VARIABLE]}-1\n".encode()
        package = _tar([(_info(".PKGINFO"), pkginfo), (program, b"echo alpha\n")])
        crafted.write_bytes(_output({"alpha/alpha.pkg.tar": package}))
        return ["/usr/bin/cat", str(crafted)]
    alpha = built({"packages/alpha/PKGBUILD": pkgbuild("alpha", "true")},
                  building(crafting))[0]
    assert alpha.entries == {"usr/bin/alpha": Entry(FILE, 0o755, b"echo alpha\n")}
    with tarfile.open(crafted) as output, tarfile.open(
            fileobj=output.extractfile("./alpha/alpha.pkg.tar")) as sent:
        assert "SCHILY.xattr.security.capability" in sent.getmember("usr/bin/alpha").pax_headers
    with tarfile.open(alpha.path) as installed:
        assert not [key for member in installed for key in member.pax_headers
                    if key.startswith("SCHILY.")]
