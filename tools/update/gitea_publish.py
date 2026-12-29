"""The Monday update's publish on this computer's Gitea (step#4379): Gitea's side of
:mod:`tools.update.publishing`, which holds every decision the publish makes and the order it
makes them in, for Gitea and GitHub (:mod:`tools.update.publish`) alike.

**The commits are made in the clone and pushed by git.**  Gitea 28.4.0's API makes a commit only
on a branch's tip (its file API's ``branch``, ``new_branch`` and ``force_push``) and makes no
tree (its source, read 2026-12-20).  Through it, a commit on the ``dev`` commit the refresh read
takes four writes for each change: a scratch branch made at that commit, the commit on it, the
change's branch moved there (``PUT /branches/{name}``, leased by ``old_commit_id``) and the
scratch branch deleted; and the commit is made before its tree can be compared with what the
branch holds.  Here each change's tree is made in a scratch index on that commit's tree and
compared first; its commit is made here, the account this runs as its author and committer; and
it is pushed once, with a lease (``--force-with-lease``): a branch is moved only from the commit
it was read at, made only where none of its name exists, and deleted only while it holds what
was read, so a push beside another changes nothing this did not read.  Whether the ``dev``
commit is ``dev``'s or in its history is the clone's answer once ``dev`` is fetched.  Pull
requests are opened and refreshed through the API.

**A closed pull request's head is Gitea's ``refs/pull/N/head``**, which Gitea moves only while
the pull request is open (``GetUnmergedPullRequestsByHeadInfo``, read at 28.4.0): it holds the
head the pull request was closed at, whatever its branch holds since.  Who closed one is its
timeline's newest ``close``; a merged one is left out.  The developer is :data:`DEVELOPER`.

Usage, at the root of a clone whose ``origin`` is the repository, git able to read it and push to
it as the credential's account::

    CREDENTIALS_DIRECTORY=<folder> python -m tools.update.gitea_publish \\
        http://127.0.0.1:3000/<owner>/<name>.git <folder> <dev-commit>

The folder ``CREDENTIALS_DIRECTORY`` names holds ``gitea``, the account and its token
(:func:`tools.update.gitea_access.credential`).  It prints a line for each branch, what it did, and
exits as :mod:`tools.update.publishing` says; 1 too where the credential cannot be read.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from tools.ci.gitcmd import DEV, GitError, git, is_ancestor, tracking
from tools.ci.gitcmd import run as git_run
from tools.ci.repo_root import REPO
from tools.update import folder, publishing
from tools.update.app import INTO
from tools.update.gitea import Gitea, GiteaError, opened
from tools.update.gitea_access import CREDENTIALS_VARIABLE, credential
from tools.update.publishing import PROPOSING, Base, Closed

#: Josh's account on this computer's Gitea, his administrator (``forge/gitea/README.md``, "The
#: accounts"): it mints no token, so only Josh, signed in to the web page, acts as it.
DEVELOPER = "josh"
#: The address each commit names beside the account that made it: the form each account of this
#: computer's Gitea is made with (``forge/gitea/README.md``, "The accounts").
_MAIL = "forge.invalid"
#: A regular file's mode in a git tree, each file a change carries.
_FILE = "100644"
#: Where the clone keeps what it fetches of the repository's branches and pull requests.
_FETCHED = "refs/remotes/origin/"
#: A timeline's name for a pull request's close.
_CLOSE = "close"


def _ours(pull: Mapping, branch: str) -> bool:
    """Whether ``pull``, as Gitea's listing describes it, is from ``branch`` of the repository
    it merges into."""
    return pull["head"]["label"] == branch and pull["head"]["repo_id"] == pull["base"]["repo_id"]


class _OnGitea(publishing.Host):
    """Gitea and the clone at ``root``, as the publish's decisions ask them
    (:class:`tools.update.publishing.Host`)."""

    name = "Gitea"
    refusals = (GiteaError, GitError)
    developer = DEVELOPER

    def __init__(self, gitea: Gitea, account: str, root: Path) -> None:
        """Ask ``gitea`` as ``account``, whose token it sends and as whom git pushes from the
        clone at ``root``."""
        self._gitea = gitea
        self._account = account
        self._root = root

    def _git(self, *args: str, environment: Mapping[str, str] | None = None) -> str:
        """One git command in the clone, which never waits on a terminal for a password: its
        output, stripped."""
        return git(self._root, *args,
                   environment={"GIT_TERMINAL_PROMPT": "0", **(environment or {})}).strip()

    def outside(self, commit: str) -> str | None:
        """``dev`` fetched, then whether the clone holds ``commit`` in its history."""
        self._git("fetch", "--quiet", "--no-tags", "origin", f"+refs/heads/{INTO}:{tracking(DEV)}")
        if git_run(self._root, "cat-file", "-e", f"{commit}^{{commit}}").returncode:
            return f"no commit of that id comes with {INTO}"
        if is_ancestor(self._root, commit, tracking(DEV)):
            return None
        return f"{INTO} at {self._git('rev-parse', tracking(DEV))[:12]} does not reach it"

    def tree_of(self, commit: str) -> str:
        """The clone's answer."""
        return self._git("rev-parse", f"{commit}^{{tree}}")

    def branches(self) -> dict[str, str]:
        """Each branch under :data:`folder.PREFIX` fetched, those gone from Gitea dropped."""
        self._git("fetch", "--quiet", "--prune", "--no-tags", "origin",
                  f"+refs/heads/{folder.PREFIX}*:{_FETCHED}{folder.PREFIX}*")
        listed = self._git("for-each-ref", "--format=%(objectname) %(refname)",
                           f"{_FETCHED}{folder.PREFIX.rstrip('/')}")
        return {ref.removeprefix(_FETCHED): commit
                for commit, ref in (line.split(" ", 1) for line in listed.splitlines())}

    def tree(self, files: Mapping[str, str], base: Base) -> str:
        """``base``'s tree read into a scratch index, each file written into the clone as its
        UTF-8 bytes and put in the index, and the index written as a tree."""
        with tempfile.TemporaryDirectory() as scratch:
            index = {"GIT_INDEX_FILE": str(Path(scratch, "index"))}
            self._git("read-tree", base.tree, environment=index)
            for name, text in files.items():
                path = Path(scratch, "file")
                path.write_bytes(text.encode("utf-8"))
                blob = self._git("hash-object", "-w", "--no-filters", str(path))
                self._git("update-index", "--add", "--cacheinfo", f"{_FILE},{blob},{name}",
                          environment=index)
            return self._git("write-tree", environment=index)

    def holds(self, commit: str, tree: str, base: Base) -> bool:
        """The clone's record of ``commit``, fetched with its branch."""
        held, *parents = self._git("log", "-1", "--format=%T %P", commit).split()
        return held == tree and parents == [base.commit]

    def commit(self, message: str, tree: str, base: Base) -> str:
        """``git commit-tree``, as the account this runs as."""
        who = {f"GIT_{role}_{part}": value for role in ("AUTHOR", "COMMITTER")
               for part, value in (("NAME", self._account),
                                   ("EMAIL", f"{self._account}@{_MAIL}"))}
        return git(self._root, "commit-tree", tree, "-p", base.commit, stdin=message,
                   environment=who).strip()

    def point(self, branch: str, commit: str, held: str | None) -> None:
        """A push leased on ``held``, or on no branch of that name where it is None."""
        self._git("push", "--quiet", f"--force-with-lease=refs/heads/{branch}:{held or ''}",
                  "origin", f"{commit}:refs/heads/{branch}")

    def open_pull(self, branch: str) -> int | None:
        """The first open pull request into ``dev`` Gitea lists from ``branch``."""
        return next((pull["number"]
                     for pull in self._gitea.listed("/pulls", state="open", base_branch=INTO)
                     if _ours(pull, branch)), None)

    def closed(self, branch: str) -> list[Closed]:
        """Gitea's closed pull requests into ``dev`` from ``branch``, the merged left out, each
        head fetched from ``refs/pull/N/head``, the newest first by number."""
        pulls = sorted((pull for pull in self._gitea.listed("/pulls", state="closed",
                                                            base_branch=INTO)
                        if pull["head"]["label"] == branch and not pull["merged"]),
                       key=lambda pull: pull["number"], reverse=True)
        if not pulls:
            return []
        self._git("fetch", "--quiet", "--no-tags", "origin",
                  *(f"+refs/pull/{pull['number']}/head:{_FETCHED}pull/{pull['number']}"
                    for pull in pulls))
        return [Closed(pull["number"], self._git("rev-parse", f"{_FETCHED}pull/{pull['number']}"),
                       pull["head"]["repo_id"] != pull["base"]["repo_id"],
                       self._closer(pull["number"]))
                for pull in pulls]

    def _closer(self, number: int) -> str | None:
        """The account of pull request ``number``'s newest close, as its timeline says; None
        where it names none."""
        closes = [event for event in self._gitea.listed(f"/issues/{number}/timeline")
                  if event["type"] == _CLOSE]
        return closes[-1]["user"]["login"] if closes and closes[-1]["user"] else None

    def proposing(self, commit: str) -> dict[str, str] | None:
        """``git diff-tree`` of ``commit`` against its parent, a deleted file left out, each of
        :data:`PROPOSING` it names read at ``commit``."""
        named = self._git("diff-tree", "-r", "--no-commit-id", "--name-only", "--diff-filter=d",
                          commit).splitlines()
        try:
            return {name: git(self._root, "cat-file", "blob", f"{commit}:{name}")
                    for name in named if name in PROPOSING}
        except UnicodeDecodeError:
            return None

    def refresh(self, number: int, change: folder.Change) -> None:
        """Gitea's edit of the pull request."""
        self._gitea.ask("PATCH", f"/pulls/{number}",
                        body={"title": change.title, "body": change.body})

    def open(self, change: folder.Change) -> int:
        """Gitea's new pull request."""
        return self._gitea.ask("POST", "/pulls", body={
            "title": change.title, "body": change.body, "head": change.branch,
            "base": INTO})["number"]

    def delete(self, branch: str, held: str) -> None:
        """A push deleting ``branch``, leased on ``held``."""
        self._git("push", "--quiet", f"--force-with-lease=refs/heads/{branch}:{held}", "origin",
                  f":refs/heads/{branch}")


def run(gitea: Gitea, account: str, root: Path, out: Path, base: str) -> int:
    """Publish each change in the folder ``out``, prepared from ``dev``'s commit ``base``, to
    ``gitea``'s repository as ``account``, from the clone at ``root``
    (:func:`tools.update.publishing.run`)."""
    return publishing.run(_OnGitea(gitea, account, root), out, base)


def main(argv: Sequence[str] | None = None, root: Path = REPO) -> int:
    """Publish the folder the command line names, prepared from the ``dev`` commit it names, to
    the repository it names, under the credential systemd handed the unit."""
    parser = argparse.ArgumentParser(prog="python -m tools.update.gitea_publish",
                                     description="The Monday update's publish on this "
                                                 "computer's Gitea (step#4379).")
    parser.add_argument("repository", help="the address git fetches the repository from")
    parser.add_argument("out", type=Path, help="the folder the refresh wrote")
    parser.add_argument("base", help="the dev commit the refresh read")
    args = parser.parse_args(argv)
    try:
        held = credential(os.environ.get(CREDENTIALS_VARIABLE, ""))
    except (OSError, ValueError) as error:
        print(f"update publish: no credential, so nothing was published: {error}",
              file=sys.stderr)
        return 1
    return run(opened(args.repository, held), held.account, root, args.out, args.base)


if __name__ == "__main__":
    sys.exit(main())
