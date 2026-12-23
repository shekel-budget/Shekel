"""root-inputs-check: one case for each kind of path it lists and each thing it asserts, each made
to fail.

Each case starts from a throwaway machine on which the check finds nothing: its files are the
machine's owner's, the test's account, writable by no one else, and its one program, which a unit
run as root runs, is the package alpha's script, which names ``/srv/named``.  The case then
breaks one thing, and the check finds it, and only it.
"""

import dataclasses
import grp
import io
import os
import pwd
import subprocess
import tarfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from build import Built
from machine import Machine
from refusal import Refusal
from root_inputs_check import check, main
from throwaway import (Build, fonts, from_repository, in_repository, install, make, make_folder,
                       not_ignoring, pkgbuild, service, units)

# alpha's script, which root runs, the file it names, and alpha's unit.
_RUN = "/usr/lib/alpha/run"
_NAMED = "/srv/named"
_UNIT = "/usr/lib/systemd/system/alpha.service"
_ALPHA = {"packages/alpha/PKGBUILD": pkgbuild(
              "alpha", 'install -Dm755 "$startdir/run" "$pkgdir/usr/lib/alpha/run"\n'
                       'install -Dm644 "$startdir/alpha.service" "$pkgdir/usr/lib/systemd/system/'
                       'alpha.service"'),
          "packages/alpha/run": f"#!/bin/sh\nexec cat {_NAMED}\n",
          "packages/alpha/alpha.service": f"[Service]\nExecStart={_RUN}\n"}

# What the check says of a path its group and others can write.
_OPEN = "has the mode 0666: its group and others can write it"

# The group numbered 65534, nobody's on Arch and nogroup on Ubuntu, named as the machine names it.
_GROUP = grp.getgrgid(65534).gr_name


@pytest.fixture(name="packages")
def _packages(built: Build) -> list[Built]:
    """alpha, built."""
    return built(_ALPHA)


@pytest.fixture(name="alpha")
def _alpha(machine: Machine, packages: list[Built]) -> Machine:
    """The throwaway machine with alpha installed, ``/srv/named`` made, and one unit, run as
    root, that runs alpha's script."""
    install(machine, packages)
    make(machine, _NAMED, "named\n")
    units(machine, {"alpha.service": service(command=[_RUN])})
    return machine


def _change(machine: Machine) -> None:
    """Add a line to alpha's script on ``machine``, dated long before it was built, so its time
    differs from its package's whenever it is changed."""
    where = machine.root / _RUN.lstrip("/")
    with where.open("a", encoding="utf-8") as script:
        script.write("echo added\n")
    os.utime(where, (1_000_000_000, 1_000_000_000))


def test_a_clean_machine_finds_nothing(alpha: Machine) -> None:
    """The machine each case starts from: every file root acts on is its owner's alone."""
    assert not check(alpha)


def test_a_path_a_root_script_names(alpha: Machine) -> None:
    """The file alpha's script names, which root runs, can be written by others."""
    make(alpha, _NAMED, "named\n", 0o666)
    assert check(alpha) == [f"script {_RUN}: {_NAMED}: {_NAMED} {_OPEN}"]


@pytest.mark.parametrize(("key", "setting"), [
    ("EnvironmentFile", {"EnvironmentFiles": ("a(sb)", [["/srv/set", False]])}),
    ("LoadCredential", {"LoadCredential": ("a(ss)", [["secret", "/srv/set"]])}),
    ("LoadCredentialEncrypted", {"LoadCredentialEncrypted": ("a(ss)", [["secret", "/srv/set"]])}),
    ("WorkingDirectory", {"WorkingDirectory": ("s", "!/srv/set")}),
    ("ReadWritePaths", {"ReadWritePaths": ("as", ["-/srv/set"])}),
])
def test_a_path_a_root_unit_reads_or_writes_by_its_settings(
        alpha: Machine, key: str, setting: dict[str, tuple[str, object]]) -> None:
    """A root unit's setting names a file others can write, marked as one it may miss."""
    make(alpha, "/srv/set", "set\n", 0o666)
    units(alpha, {"set.service": service(**setting)})
    assert check(alpha) == [f"set.service {key}: /srv/set: /srv/set {_OPEN}"]


def test_a_path_a_root_command_line_names(alpha: Machine) -> None:
    """A root unit's command names, as an argument, a file others can write."""
    make(alpha, "/srv/argument", "argument\n", 0o666)
    units(alpha, {"alpha.service": service(command=[_RUN, "--file=/srv/argument"])})
    assert check(alpha) == [f"alpha.service ExecStart: /srv/argument: /srv/argument {_OPEN}"]


def test_a_units_file_and_its_drop_in(alpha: Machine) -> None:
    """A unit's file and its drop-in, which systemd reads as root, can be written by others,
    though the unit runs as another account."""
    unit, drop_in = "/etc/systemd/system/user.service", "/etc/systemd/system/user.service.d/a.conf"
    for path in (unit, drop_in):
        make(alpha, path, "[Service]\n", 0o666)
    units(alpha, {"user.service": service(user="nobody", FragmentPath=("s", unit),
                                          DropInPaths=("as", [drop_in]))})
    assert check(alpha) == [f"user.service's unit file: {drop_in}: {drop_in} {_OPEN}",
                            f"user.service's unit file: {unit}: {unit} {_OPEN}"]


@pytest.mark.parametrize(("user", "marks", "listed"), [
    ("nobody", [], False), ("nobody", ["privileged"], True), ("nobody", ["no-setuid"], True),
    ("root", [], True), ("0", [], True)])
def test_a_command_runs_as_root_by_its_unit_or_its_mark(
        alpha: Machine, user: str, marks: list[str], listed: bool) -> None:
    """A command runs as root when its unit does or it is marked ``+`` or ``!``: only then is
    the file it names listed."""
    make(alpha, "/srv/argument", "argument\n", 0o666)
    units(alpha, {"alpha.service": service(user=user, command=[_RUN, "/srv/argument"],
                                           marks=marks)})
    assert check(alpha) == ([f"alpha.service ExecStart: /srv/argument: /srv/argument {_OPEN}"]
                            if listed else [])


def test_an_entry_on_sudos_path(alpha: Machine) -> None:
    """An entry of ``/usr/local/bin`` is a link to a script no package holds, which others can
    write."""
    make(alpha, "/srv/tool", "#!/bin/sh\n", 0o777)
    (make_folder(alpha, "/usr/local/bin") / "tool").symlink_to("/srv/tool")
    assert check(alpha) == [
        "/usr/local/bin: /usr/local/bin/tool: /srv/tool has the mode 0777: its group and others "
        "can write it",
        "/usr/local/bin: /usr/local/bin/tool: no package holds /srv/tool",
        "/usr/local/bin: /usr/local/bin/tool: no package holds /usr/local/bin/tool"]


def test_a_pacman_hooks_program(alpha: Machine) -> None:
    """A hook no package holds runs a command naming a file others can write."""
    make(alpha, "/srv/argument", "argument\n", 0o666)
    make(alpha, "/usr/share/libalpm/hooks/a.hook",
         f"[Trigger]\nType = Package\nOperation = Install\nTarget = *\n[Action]\n"
         f"When = PostTransaction\nExec = {_RUN} /srv/argument\n")
    assert check(alpha) == [f"pacman hook /usr/share/libalpm/hooks/a.hook: /srv/argument: "
                            f"/srv/argument {_OPEN}"]


def test_a_pacman_hook_file(alpha: Machine) -> None:
    """A hook file, which pacman reads as root, can be written by others."""
    make(alpha, "/usr/share/libalpm/hooks/a.hook", "[Action]\nWhen = PostTransaction\n", 0o666)
    assert check(alpha) == [f"pacman's hooks: /usr/share/libalpm/hooks/a.hook: "
                            f"/usr/share/libalpm/hooks/a.hook {_OPEN}"]


def test_the_login_screens_theme_and_fonts(alpha: Machine) -> None:
    """sddm's settings choose a theme, one of whose files others can write; so can a font's."""
    make(alpha, "/etc/sddm.conf", "[Theme]\nCurrent=plain\n")
    make(alpha, "/usr/share/sddm/themes/plain/Main.qml", "Item {}\n", 0o666)
    make(alpha, "/usr/share/fonts/a.ttf", "font\n", 0o666)
    fonts(alpha, ["/usr/share/fonts/a.ttf"])
    assert check(alpha) == [
        f"the login screen's fonts: /usr/share/fonts/a.ttf: /usr/share/fonts/a.ttf {_OPEN}",
        f"the login screen's theme: /usr/share/sddm/themes/plain/Main.qml: "
        f"/usr/share/sddm/themes/plain/Main.qml {_OPEN}"]


def test_a_program_changed_from_its_package(alpha: Machine) -> None:
    """alpha's script, which root runs, is not what alpha installed."""
    _change(alpha)
    assert check(alpha) == [
        f"alpha.service ExecStart: {_RUN}: {_RUN} is changed from its package alpha: "
        f"Modification time mismatch, Size mismatch, SHA256 checksum mismatch"]


def test_a_folder_above_a_path(alpha: Machine) -> None:
    """Others can write the folder above the file alpha's script names."""
    (alpha.root / "srv").chmod(0o777)
    assert check(alpha) == [f"script {_RUN}: {_NAMED}: /srv has the mode 0777: its group and "
                            f"others can write it"]


def test_a_path_that_is_not_the_owners(alpha: Machine) -> None:
    """The machine's files are root's, and the test's account owns them: each entry each walk
    passes is found, the machine's root folder first."""
    me = pwd.getpwuid(os.getuid()).pw_name
    found = "\n".join(check(dataclasses.replace(alpha, owner=(0, 0))))
    for line in (f"script {_RUN}: {_NAMED}: {_NAMED} belongs to {me}:",
                 f"script {_RUN}: {_NAMED}: /srv belongs to {me}:",
                 f"alpha.service ExecStart: {_RUN}: / belongs to {me}:",
                 f"alpha.service ExecStart: {_RUN}: {_RUN} belongs to {me}:"):
        assert line in found


@pytest.mark.parametrize(("entry", "on", "said"), [
    ("u:nobody:w", _NAMED, f"{_NAMED}: its ACL lets the account nobody (65534) write it"),
    ("g:65534:rw", _NAMED, f"{_NAMED}: its ACL lets the group {_GROUP} (65534) write it"),
    ("d:o::rw", "/srv", "/srv: its default ACL lets others write it")])
def test_an_acl_that_grants_a_write(alpha: Machine, entry: str, on: str, said: str) -> None:
    """An ACL lets an account or a group write the file alpha's script names, or a folder's
    default ACL lets others write what is made in it; the mode of each says no one may."""
    where = str(alpha.root / on.lstrip("/"))
    subprocess.run(["/usr/bin/setfacl", "-m", entry, where], check=True)
    subprocess.run(["/usr/bin/chmod", "go-w", where], check=True)
    assert check(alpha) == [f"script {_RUN}: {_NAMED}: {said}"]


@pytest.fixture(name="read_only")
def _read_only() -> Iterator[Callable[[Machine], None]]:
    """Makes each file and folder of a throwaway machine read-only, even for its owner, and
    writable by its owner again after the test, so they can be removed."""
    made: list[Path] = []

    def read_only(machine: Machine) -> None:
        """Make each file and folder of ``machine`` read-only."""
        for path in [machine.root, *machine.root.rglob("*")]:
            if not path.is_symlink():
                path.chmod(0o555 if path.is_dir() else 0o444)
                made.append(path)
    yield read_only
    for path in made:
        path.chmod(0o755 if path.is_dir() else 0o644)


def test_a_write_tried_as_another_account(alpha: Machine,
                                          read_only: Callable[[Machine], None]) -> None:
    """A write is tried as each account the machine has but its owner: here the test's own, which
    owns every file, so its files are made read-only.  It may write none of them until one is
    made writable by its owner, which no mode, owner or ACL check finds."""
    me = pwd.getpwuid(os.getuid())
    units(alpha, {"env.service": service(EnvironmentFiles=("a(sb)", [[_NAMED, False]]))})
    trying = dataclasses.replace(alpha, others=lambda: [me])
    read_only(alpha)
    assert not check(trying)
    (alpha.root / _NAMED.lstrip("/")).chmod(0o644)
    assert check(trying) == [
        f"env.service EnvironmentFile: {_NAMED}: {_NAMED} can be written by {me.pw_name}"]


def test_what_arch_installs_is_trusted_until_it_changes(
        alpha: Machine, packages: list[Built]) -> None:
    """alpha is installed from the machine's repository, signed, as Arch's packages are: what its
    script names is not followed, until the script is changed."""
    from_repository(alpha, packages)
    make(alpha, _NAMED, "named\n", 0o666)
    assert not check(alpha)
    _change(alpha)
    assert f"script {_RUN}: {_NAMED}: {_NAMED} {_OPEN}" in check(alpha)


def test_a_unit_of_arch_is_trusted_and_one_it_changes_is_not(
        alpha: Machine, packages: list[Built]) -> None:
    """A unit whose file is Arch's is not followed; one a drop-in of the homelab's changes is."""
    make(alpha, "/srv/argument", "argument\n", 0o666)
    from_repository(alpha, packages)
    command = service(command=[_RUN, "/srv/argument"], FragmentPath=("s", _UNIT))
    units(alpha, {"alpha.service": command})
    assert not check(alpha)
    make(alpha, "/etc/systemd/system/alpha.service.d/a.conf", "[Service]\n")
    units(alpha, {"alpha.service": command | {"DropInPaths": (
        "as", ["/etc/systemd/system/alpha.service.d/a.conf"])}})
    assert check(alpha) == [f"alpha.service ExecStart: /srv/argument: /srv/argument {_OPEN}"]


def test_a_package_nobody_signed_is_followed_though_a_repository_holds_its_name(
        alpha: Machine, packages: list[Built]) -> None:
    """The machine's repository holds alpha, signed, and the alpha installed came unsigned from a
    file, as the homelab's own do: what its script names is followed.  So too once it is
    installed over the repository's own."""
    make(alpha, _NAMED, "named\n", 0o666)
    found = [f"script {_RUN}: {_NAMED}: {_NAMED} {_OPEN}"]
    in_repository(alpha, packages)
    assert check(alpha) == found
    from_repository(alpha, packages)
    assert not check(alpha)
    install(alpha, packages)
    assert check(alpha) == found


def test_a_package_its_repository_does_not_sign_is_followed(
        alpha: Machine, packages: list[Built]) -> None:
    """alpha is installed from a repository that signs nothing, so pacman checked only its sum:
    what its script names is followed."""
    from_repository(alpha, packages, signed=False)
    assert "Validated By    : SHA-256 Sum\n" in subprocess.run(
        [*alpha.commands.pacman, "-Qi", "alpha"], check=True, capture_output=True, text=True,
        env={"PATH": "/usr/bin", "LC_ALL": "C"}).stdout
    make(alpha, _NAMED, "named\n", 0o666)
    assert check(alpha) == [f"script {_RUN}: {_NAMED}: {_NAMED} {_OPEN}"]


def test_a_signed_package_is_trusted_once_no_repository_holds_it(
        alpha: Machine, packages: list[Built]) -> None:
    """alpha was installed signed, and the machine's repository has since dropped it: what its
    script names is still not followed."""
    from_repository(alpha, packages)
    in_repository(alpha, [])
    make(alpha, _NAMED, "named\n", 0o666)
    assert not check(alpha)


def test_a_packages_own_text_cannot_say_it_was_signed(built: Build, machine: Machine) -> None:
    """A package's description holds, between carriage returns, what pacman says last of a signed
    package and then first of another: neither is taken for signed."""
    built_alpha = built(_ALPHA)[0]
    forged = built_alpha.path.with_name("forged.pkg.tar")
    with tarfile.open(built_alpha.path) as read, tarfile.open(forged, "w") as written:
        for member in read:
            path = member.name
            content = read.extractfile(member).read() if member.isreg() else b""
            if path == ".PKGINFO":
                content = content.replace(b"pkgdesc = a test",
                                          b"pkgdesc = a test\rValidated By    : Signature\r\r"
                                          b"Name            : beta")
                member.size = len(content)
            written.addfile(member, io.BytesIO(content))
    machine.install([forged])
    assert b"\rValidated By    : Signature" in subprocess.run(
        [*machine.commands.pacman, "-Qi", "alpha"], check=True, capture_output=True,
        env={"PATH": "/usr/bin", "LC_ALL": "C"}).stdout
    assert not machine.signed()


def test_an_answer_without_how_a_package_was_validated_is_refused(alpha: Machine) -> None:
    """pacman describes a package and not how it was validated: the check refuses, rather than
    take none, or each, for Arch's."""
    with pytest.raises(Refusal, match=r"^pacman describes a package by 'Name            : a', "
                                      r"not its name and how it was validated$"):
        check(dataclasses.replace(alpha, commands=dataclasses.replace(
            alpha.commands, pacman=("/usr/bin/printf", "Name            : a\n\n"))))


def test_an_upgrade_that_would_replace_a_homelab_package(alpha: Machine) -> None:
    """pacman.conf lacks the line that has an upgrade leave the homelab's packages alone."""
    not_ignoring(alpha)
    assert check(alpha) == [
        "/etc/pacman.conf has no line IgnorePkg = homelab-* under [options]: yay would replace a "
        "homelab package with one of its name that anyone publishes in the AUR"]


def test_a_walk_stops_at_the_kernels_folders(alpha: Machine) -> None:
    """A root command names a link into ``/proc``, as ``/dev/stdin`` is, and a path in it: what
    they lead to is not walked."""
    make(alpha, "/proc/self/fd/0", "", 0o666)
    (make_folder(alpha, "/dev") / "stdin").symlink_to("/proc/self/fd/0")
    units(alpha, {"alpha.service": service(command=[_RUN, "/dev/stdin", "/proc/self/fd/0"])})
    assert not check(alpha)


def test_the_check_runs_only_as_root(capsys: pytest.CaptureFixture[str]) -> None:
    """Run by the test's account, it refuses, and says how to run it."""
    assert main([]) == 1
    assert capsys.readouterr().err == ("root-inputs-check: cannot check: it runs only as root: "
                                       "sudo root-inputs-check\n")


def test_a_check_that_cannot_ask_systemd_refuses(machine: Machine) -> None:
    """busctl fails: the check refuses, rather than pass with no unit read."""
    with pytest.raises(Refusal, match=r"^busctl call /org/freedesktop/systemd1 "
                                      r"org\.freedesktop\.systemd1\.Manager ListUnits, exit 1"):
        check(dataclasses.replace(machine, commands=dataclasses.replace(
            machine.commands, busctl=("/usr/bin/false",))))
