#!/usr/bin/python3 -EsB
"""root-inputs-check: find each file root acts on that an account but root can write.

It lists everything root acts on (``inputs.py``), and walks each path as the kernel does
(``walk.py``).  Of each entry a walk passes, each folder above the path, each link and what the
path names at the end, it asserts that:

- it is root's;
- no group and no other account can write it, by its mode, its ACL or a folder's default ACL;
- a write to it, tried as each account but root, is refused (``access(2)``);

and of each program, that each link its walk passes and the file it ends at is a package's file,
which ``pacman -Qkk`` finds unchanged.

It finds too that an upgrade would not leave the homelab's packages alone
(``convention.unprotected``): one that replaced a package would have root run what nobody approved.

A link's own mode means nothing, so of a link only its owner is checked.  So too of a device or a
socket: a write to one reaches its driver or the program serving it, and changes no file root
reads.

It prints each finding on a line of its own, naming why root acts on the path, the path, and what
is wrong, and exits 1 on any.  homelab-apply runs it at the end of every apply (``install.py``),
and its timer each night, which alerts through ``notify-failure@``.  It runs as root, in no
sandbox: a path mounted read-only for it would refuse every write it tried, and it would measure
nothing.
"""

import argparse
import errno
import grp
import os
import pwd
import stat
import struct
import subprocess
import sys

from convention import unprotected
from inputs import Input, inputs
from machine import THIS, Machine, named
from refusal import Refusal
from terminal import visible, visible_lines
from walk import Node, Walk, on, walk

# A write tried as an account: each path given on the standard input, ended by a NUL, that the
# account may write is printed, by its place.
_TRY = """import os, sys
for index, path in enumerate(sys.stdin.buffer.read().split(b"\\0")[:-1]):
    if os.access(path, os.W_OK):
        print(index)
"""

# The tags of an ACL's entries (acl(5), <linux/posix_acl.h>), and the bit that grants a write.
_OWNER, _USER, _GROUP_OWNER, _GROUP, _MASK, _OTHERS = 0x01, 0x02, 0x04, 0x08, 0x10, 0x20
_WRITE = 0x02

# An ACL's header and each of its entries: tag, permissions and id, little-endian.
_HEADER, _ENTRY = 4, struct.Struct("<HHI")


def main(arguments: list[str]) -> int:
    """Run root-inputs-check with the command line ``arguments``; its exit status."""
    parser = argparse.ArgumentParser(prog="root-inputs-check",
                                     description=__doc__.splitlines()[0])
    parser.parse_args(arguments)
    try:
        if os.geteuid() != 0:
            raise Refusal("it runs only as root: sudo root-inputs-check")
        os.chdir("/")
        found = check(THIS)
    except Refusal as refusal:
        print(f"root-inputs-check: cannot check: {visible_lines(str(refusal))}", file=sys.stderr)
        return 1
    for line in found:
        print(visible(line))
    print(f"root-inputs-check: {len(found)} found", file=sys.stderr)
    return 1 if found else 0


def check(machine: Machine) -> list[str]:
    """Each finding on ``machine``, a line each, in order.

    Raises Refusal when what root acts on cannot be listed, a write cannot be tried, or pacman's
    configuration cannot be read.
    """
    listed = inputs(machine)
    walks = {entry.path: walk(machine.root, entry.path) for entry in listed}
    nodes = {node.path: node for walked in walks.values() for node in walked.nodes}
    wrong = {path: _wrong(machine, node) for path, node in nodes.items()}
    for path, accounts in _writable(machine, [node.path for node in nodes.values()
                                              if _written(node)]).items():
        wrong[path].append(f"{path} can be written by {', '.join(accounts)}")
    unpackaged = _unpackaged(machine, [walks[entry.path] for entry in listed if entry.program])
    found = set()
    for entry in listed:
        walked = walks[entry.path]
        why = [problem for node in walked.nodes for problem in wrong[node.path]]
        why += [walked.problem] if walked.problem else []
        if entry.program:
            why += [problem for path in _packaged(walked) for problem in unpackaged.get(path, [])]
        found.update(_line(entry, problem) for problem in why)
    if exposed := unprotected(machine):
        found.add(exposed)
    return sorted(found)


def _line(entry: Input, problem: str) -> str:
    """The finding's line: why root acts on ``entry``'s path, the path, and ``problem``."""
    return f"{entry.source}: {entry.path}: {problem}"


def _wrong(machine: Machine, node: Node) -> list[str]:
    """What is wrong with ``node``, by its owner, mode and ACLs."""
    found = node.found
    wrong = []
    if found.st_uid != machine.owner[0]:
        wrong.append(f"{node.path} belongs to {named(found.st_uid, found.st_gid)}")
    if not _written(node):
        return wrong
    mode = stat.S_IMODE(found.st_mode)
    writers = [who for who, bit in (("its group", stat.S_IWGRP), ("others", stat.S_IWOTH))
               if mode & bit]
    if writers:
        wrong.append(f"{node.path} has the mode {mode:04o}: {' and '.join(writers)} can write it")
    return wrong + _acl(machine, node)


def _written(node: Node) -> bool:
    """Whether a write to ``node`` changes what root reads there: a file, folder or pipe."""
    return stat.S_ISREG(node.found.st_mode) or stat.S_ISDIR(node.found.st_mode) or (
        stat.S_ISFIFO(node.found.st_mode))


def _acl(machine: Machine, node: Node) -> list[str]:
    """Each write ``node``'s ACLs grant an account but its owner.

    A folder's default ACL is the ACL of what is made in it, so its grants are wrong too.
    Raises Refusal when an ACL cannot be read.
    """
    wrong = []
    for name, which in (("system.posix_acl_access", "its ACL"),
                        ("system.posix_acl_default", "its default ACL")):
        try:
            acl = os.getxattr(on(machine.root, node.path), name, follow_symlinks=False)
        except OSError as error:
            if error.errno in (errno.ENODATA, errno.EOPNOTSUPP):
                continue
            raise Refusal(f"{node.path}'s ACL cannot be read: {error.strerror}") from error
        for tag, permissions, number in _ENTRY.iter_unpack(acl[_HEADER:]):
            if permissions & _WRITE and tag not in (_OWNER, _MASK):
                wrong.append(f"{node.path}: {which} lets {_whom(tag, number)} write it")
    return wrong


def _whom(tag: int, number: int) -> str:
    """Whom an ACL's entry, of ``tag`` and naming ``number``, is for."""
    if tag == _USER:
        try:
            return f"the account {pwd.getpwuid(number).pw_name} ({number})"
        except KeyError:
            return f"the account {number}"
    if tag == _GROUP:
        try:
            return f"the group {grp.getgrgid(number).gr_name} ({number})"
        except KeyError:
            return f"the group {number}"
    return {_GROUP_OWNER: "its group", _OTHERS: "others"}.get(tag, f"an entry tagged {tag}")


def _writable(machine: Machine, paths: list[str]) -> dict[str, list[str]]:
    """Each of ``paths`` that an account of ``machine``'s others may write, to those accounts.

    The write is tried as each account, its groups its own, by ``setpriv`` but for the account
    this runs as.  Raises Refusal when it cannot be tried.
    """
    given = b"".join(os.fsencode(on(machine.root, path)) + b"\0" for path in paths)
    found: dict[str, list[str]] = {}
    for account in machine.others():
        command = ["/usr/bin/python3", "-EsI", "-c", _TRY]
        if account.pw_uid != os.getuid():
            command = ["/usr/bin/setpriv", f"--reuid={account.pw_uid}",
                       f"--regid={account.pw_gid}", "--init-groups", "--", *command]
        ran = subprocess.run(command, input=given, capture_output=True, check=False,
                             env={"PATH": "/usr/bin"})
        if ran.returncode != 0:
            raise Refusal(f"a write cannot be tried as {account.pw_name}, exit {ran.returncode}: "
                          f"{ran.stderr.decode('utf-8', 'replace').strip()}")
        for index in ran.stdout.split():
            found.setdefault(paths[int(index)], []).append(account.pw_name)
    return found


def _packaged(walked: Walk) -> list[str]:
    """Each path of a program's walk that must be a package's file: each link it passes, and the
    file it ends at.  None when it ends at no file, which runs nothing."""
    if walked.end is None or not stat.S_ISREG(walked.end.found.st_mode):
        return []
    return [node.path for node in walked.nodes if stat.S_ISLNK(node.found.st_mode)] + [
        walked.end.path]


def _unpackaged(machine: Machine, walks: list[Walk]) -> dict[str, list[str]]:
    """Each path of the programs ``walks`` that is not a package's file unchanged, to why.

    Raises Refusal when pacman cannot say.
    """
    paths = sorted({path for walked in walks for path in _packaged(walked)})
    packaged = machine.packaged(paths)
    wrong = {}
    for path in paths:
        if path not in packaged:
            wrong[path] = [f"no package holds {path}"]
        elif changed := packaged[path][1]:
            wrong[path] = [f"{path} is changed from its package {packaged[path][0]}: "
                           f"{', '.join(changed)}"]
    return wrong


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
