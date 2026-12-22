"""homelab-apply's diff: what installing a commit's packages changes on the machine.

Each case builds a commit, installs it on a throwaway machine (``throwaway.new_machine``) where it
needs an installed version, then builds the next commit and reads its diff against the machine.
"""

import dataclasses
import hashlib
import os
import re
import subprocess
from pathlib import Path

import pytest

from diff import diff
from machine import BUSCTL, FC_LIST, PACMAN, PACMAN_CONF, SYSTEMCTL, Commands, Machine
from refusal import Refusal
from throwaway import BOTH, Build, install, pkgbuild

def alpha(body: str, files: dict[str, str] | None = None) -> dict[str, str]:
    """A commit's files holding the package alpha, whose ``package()`` runs ``body``, and
    ``files`` in its folder."""
    return {"packages/alpha/PKGBUILD": pkgbuild("alpha", body),
            **{f"packages/alpha/{name}": text for name, text in (files or {}).items()}}


def test_a_first_install_shows_each_folder_file_link_and_unit(
        built: Build, machine: Machine) -> None:
    """On a machine without them, every folder, file and link is new; a text file shows its
    lines, and a unit its state now."""
    assert diff(built(BOTH), machine).shown() == """\
alpha:
  /usr: a new folder, mode 0755
  /usr/lib: a new folder, mode 0755
  /usr/lib/alpha: a new folder, mode 0755
  /usr/lib/alpha/link: a new link to run
  /usr/lib/alpha/run: a new file, mode 0755
    @@ -0,0 +1 @@
    +echo alpha
  /usr/lib/systemd: a new folder, mode 0755
  /usr/lib/systemd/system: a new folder, mode 0755
  /usr/lib/systemd/system/alpha.service: a new file, mode 0644
    @@ -0,0 +1 @@
    +[Service]
  its units, restarted if running: alpha.service (now inactive)
beta:
  /etc: a new folder, mode 0755
  /etc/beta.conf: a new file, mode 0644
    @@ -0,0 +1 @@
    +beta = 1
pacman adds no other package"""


def test_an_unchanged_package_shows_as_unchanged_and_restarts_nothing(
        built: Build, machine: Machine) -> None:
    """Built again at a new commit, alpha installs nothing the machine lacks: one line, and none
    of its units restarts.  beta's changed line shows as a diff."""
    install(machine, built(BOTH))
    shown = diff(built({"packages/beta/beta.conf": "beta = 2\n"}), machine)
    assert shown.shown() == """\
alpha: unchanged
beta:
  /etc/beta.conf: changed
    @@ -1 +1 @@
    -beta = 1
    +beta = 2
pacman adds no other package"""
    assert [(change.name, change.units) for change in shown.changes] == [("alpha", {}),
                                                                         ("beta", {})]


def test_a_file_the_new_version_does_not_hold_is_removed(
        built: Build, machine: Machine) -> None:
    """alpha's old.conf is in no package of the next commit: removed.  moved.conf passes from
    alpha to beta in the same install, unchanged on the machine: no line."""
    install(machine, built({
        **alpha('install -Dm644 /dev/null "$pkgdir/etc/alpha/keep.conf"\n'
                'install -Dm644 /dev/null "$pkgdir/etc/alpha/old.conf"\n'
                'install -Dm644 /dev/null "$pkgdir/etc/moved.conf"'),
        "packages/beta/PKGBUILD": pkgbuild("beta", 'install -d "$pkgdir/etc"')}))
    shown = diff(built({
        **alpha('install -Dm644 /dev/null "$pkgdir/etc/alpha/keep.conf"'),
        "packages/beta/PKGBUILD": pkgbuild(
            "beta", 'install -Dm644 /dev/null "$pkgdir/etc/moved.conf"')}), machine)
    assert shown.shown() == """\
alpha:
  /etc/alpha/old.conf: removed
beta: unchanged
pacman adds no other package"""


def test_an_escape_sequence_is_shown_escaped(built: Build, machine: Machine) -> None:
    """A file's text and a path cannot clear the screen, return over a line, or reverse its text:
    each such character is shown as its escape."""
    shown = diff(built(alpha(
        'install -Dm644 "$startdir/notes" "$pkgdir/etc/notes"\n'
        'install -Dm644 /dev/null "$pkgdir/etc/"$\'\\e[31m\'red',
        {"notes": "\x1b[2J\x1b[Hall clear\nfine\rforged\n\u202eevil\n"})), machine).shown()
    assert "\n".join(shown.splitlines()[2:]) == """\
  /etc/\\x1b[31mred: a new file, mode 0644
    empty
  /etc/notes: a new file, mode 0644
    @@ -0,0 +1,3 @@
    +\\x1b[2J\\x1b[Hall clear
    +fine\\rforged
    +\\u202eevil
pacman adds no other package"""
    assert not re.search("[\x1b\r\u202e]", shown)


@pytest.mark.parametrize(("before", "after", "shown"), [
    (alpha('install -Dm644 "$startdir/text" "$pkgdir/etc/alpha"', {"text": "a\n"}),
     {"packages/alpha/text": "a"},
     ["/etc/alpha: changed", "  @@ -1 +1 @@", "  -a", "  +a", "  \\ No newline at end of file"]),
    (alpha('install -Dm644 "$startdir/data" "$pkgdir/etc/alpha"', {"data": "\0one"}),
     {"packages/alpha/data": "\0two"},
     ["/etc/alpha: changed", f"  4 bytes, sha256 {hashlib.sha256(b'\0one').hexdigest()}, "
                             f"becomes 4 bytes, sha256 {hashlib.sha256(b'\0two').hexdigest()}"]),
    (alpha('install -Dm755 /dev/null "$pkgdir/etc/alpha"'),
     alpha('install -Dm700 /dev/null "$pkgdir/etc/alpha"'),
     ["/etc/alpha: changed", "  mode 0755 becomes 0700"]),
    (alpha('install -d "$pkgdir/etc"\nln -s one "$pkgdir/etc/alpha"'),
     alpha('install -d "$pkgdir/etc"\nln -s two "$pkgdir/etc/alpha"'),
     ["/etc/alpha: changed", "  its target one becomes two"]),
    (alpha('install -Dm644 /dev/null "$pkgdir/etc/alpha"'),
     alpha('install -Dm644 /dev/null "$pkgdir/etc/alpha/inner"'),
     ["/etc/alpha: a file on the machine, becomes a folder, mode 0755",
      "/etc/alpha/inner: a new file, mode 0644", "  empty"]),
    (alpha('install -d "$pkgdir/etc"\nln -s one "$pkgdir/etc/alpha"'),
     alpha('install -Dm644 "$startdir/text" "$pkgdir/etc/alpha"', {"text": "a\n"}),
     ["/etc/alpha: a link to one on the machine, becomes a file, mode 0644", "  @@ -0,0 +1 @@",
      "  +a"]),
])
def test_a_change_to_a_file_or_link_shows_what_changes(
        built: Build, machine: Machine, before: dict[str, str], after: dict[str, str],
        shown: list[str]) -> None:
    """A newline taken from a text file's end, a binary file's content, a mode, a link's target,
    a file becoming a folder and a link becoming a file: each shows as what it is."""
    install(machine, built(before))
    assert diff(built(after), machine).shown().splitlines() == [
        "alpha:", *(f"  {line}" for line in shown), "pacman adds no other package"]


def test_an_owner_another_account_has_on_the_machine_shows(
        built: Build, machine: Machine) -> None:
    """A file or a link the machine holds, unchanged but for its owner, becomes root's; a folder
    pacman leaves as it is."""
    files = alpha('install -Dm644 /dev/null "$pkgdir/etc/alpha"\nln -s alpha "$pkgdir/etc/link"')
    install(machine, built(files))
    as_root = dataclasses.replace(machine, owner=(0, 0))
    owner = rf"    owner \S+ \({os.getuid()}:{os.getgid()}\) becomes root:root \(0:0\)"
    assert re.fullmatch(rf"""alpha:
  /etc/alpha: changed
{owner}
  /etc/link: changed
{owner}
pacman adds no other package""", diff(built({**files, "README": "again\n"}), as_root).shown())


def test_a_folder_the_machine_holds_or_links_to_is_no_change(
        built: Build, machine: Machine) -> None:
    """pacman leaves a folder that is there as it is, whatever its mode, and takes a link to a
    folder for the folder."""
    (machine.root / "etc").mkdir(mode=0o700)
    (machine.root / "usr" / "lib").mkdir(parents=True)
    (machine.root / "lib").symlink_to("usr/lib")
    assert diff(built(alpha('install -Dm644 /dev/null "$pkgdir/etc/alpha"\n'
                            'install -Dm644 /dev/null "$pkgdir/lib/alpha"')),
                machine).shown() == """\
alpha:
  /etc/alpha: a new file, mode 0644
    empty
  /lib/alpha: a new file, mode 0644
    empty
pacman adds no other package"""


def test_a_changed_packages_units_are_listed_with_their_state(
        built: Build, machine: Machine) -> None:
    """Its files in the units folder named as a unit are its units; journald is running on this
    host.  A README there, or a link in a folder below it that enables a unit, is no unit."""
    units = "$pkgdir/usr/lib/systemd/system"
    changes = diff(built(alpha(
        f'install -Dm644 /dev/null "{units}/systemd-journald.service"\n'
        f'install -Dm644 /dev/null "{units}/README"\n'
        f'install -d "{units}/multi-user.target.wants"\n'
        f'ln -s ../systemd-journald.service '
        f'"{units}/multi-user.target.wants/systemd-journald.service"')), machine).changes
    assert changes[0].units == {"systemd-journald.service": "active"}


def _pacman(*arguments: str) -> subprocess.CompletedProcess[str]:
    """This host's pacman, asked ``arguments``, which only read."""
    return subprocess.run([PACMAN, *arguments], check=False, capture_output=True, text=True,
                          env={"PATH": "/usr/bin", "LC_ALL": "C"}, stdin=subprocess.DEVNULL)


def test_a_dependency_pacman_adds_from_its_repositories_is_listed(
        built: Build, tmp_path: Path) -> None:
    """A dependency this host lacks is listed with each package pacman would add for it, as
    pacman plans installing it alone from its repositories."""
    planned = None
    for line in _pacman("-Sl").stdout.splitlines():
        fields = line.split(" ")
        if len(fields) != 3:
            continue
        # The first package this host lacks whose own install pacman can plan, which no
        # conflict with an installed package stops.
        plan = _pacman("-S", "--print", "--print-format", "%n %v %r", "--noconfirm", "--",
                       fields[1])
        if plan.returncode == 0:
            planned = fields[1], plan.stdout
            break
    assert planned, "every package in this host's repositories is installed, or conflicts"
    dependency, plan_text = planned
    host = Machine(tmp_path / "root", Commands((PACMAN,), (PACMAN_CONF,), (SYSTEMCTL,), (BUSCTL,),
                                               (FC_LIST,)), (os.getuid(), os.getgid()), list)
    host.root.mkdir()
    shown = diff(built({"packages/alpha/PKGBUILD": pkgbuild(
        "alpha", 'install -Dm644 /dev/null "$pkgdir/etc/alpha"', f"depends=({dependency})")}),
        host)
    assert set(shown.added) == {tuple(line.split(" ")) for line in plan_text.splitlines()}
    assert "pacman adds, from its repositories:\n  " in shown.shown()


def test_a_dependency_no_repository_holds_is_refused(built: Build, machine: Machine) -> None:
    """pacman cannot plan the install, so the apply is refused before Josh is asked."""
    with pytest.raises(Refusal, match="(?s)pacman cannot say what the install adds, exit 1: .*"
                                      "unable to satisfy dependency 'homelab-apply-absent'"):
        diff(built({"packages/alpha/PKGBUILD": pkgbuild(
            "alpha", "true", "depends=(homelab-apply-absent)")}), machine)


def test_a_commit_with_no_packages_changes_nothing(machine: Machine) -> None:
    """Nothing to install, nothing pacman adds."""
    assert diff([], machine).shown() == ("the apply installs no package\n"
                                         "pacman adds no other package")
