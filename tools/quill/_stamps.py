"""CI's backstop to the commit hook (ruling plan#1872; plan#1861's spec, item 5): a card's pull
request is refused while a commit it brings names no task under the card.

**Each commit made on ``card/N`` names the task under N it builds**, by the trailer ``Task:
plan#T`` the commit hook stamps (``tools/quill/commit_hook.py``).  A hook can be skipped -- a
commit made with both ``--no-verify`` and the editor, a clone whose hooks were never
installed, work committed on another branch and merged in -- so CI's landing check judges the
claim's commits again where its pull request lands (``tools/quill/landing.py``, on a change
from ``card/N`` recording card N): it sends the plan tracker's door each of the claim's own
commits (:func:`_git.stamps`: those neither ``dev`` nor ``main`` holds) held to naming a task
(:func:`work`), each with the tasks its trailers name, and the door, which says which card a
task is under, refuses one naming no task, and one for each card it names that is no task under
N (rule 7).  Never held to it:

- a merge, which builds nothing of its own;
- the claim's commit, which ``quill claim`` makes from objects alone, so no hook runs: a commit
  of one parent whose whole change writes the card's marker (on ``dev``, or with ``--here`` on
  the commit checked out), and every commit it was made on, ``--here``'s work already started,
  which was made on no ``card/N``.  Where several such commits are, those no other grew from
  bound the claim, so a commit later rewriting the marker alone frees nothing made before it;
- a commit whose tree does not hold the hook's code (:data:`HOOK`), which pre-commit's entry
  runs from the working tree (``.venv/bin/python -m tools.quill.commit_hook``), so no hook
  stamped it: a branch claimed before the hook landed is held from the commits made once it
  takes the hook in by a merge of ``dev`` (the spec's item 12).  A rebase onto ``dev`` instead
  gives every older commit a tree holding the code, so each is held.  A tree holding the code
  is held whatever its pre-commit configuration says, so a hook taken out of it fails closed.

A refused commit is put right by rewording it, which rewrites the claim from it on, so the push
that follows is forced, with a lease on the tip ``origin`` holds, as the door's sentence says.
"""
from __future__ import annotations

from pathlib import Path

from tools.ci.gitcmd import is_ancestor
from tools.quill import _git, commit_hook

#: The hook's code as a tree holds it: the module pre-commit's entry runs (``.venv/bin/python
#: -m tools.quill.commit_hook``), at the path Python reads that name from in the working tree.
HOOK = f"{commit_hook.__name__.replace('.', '/')}.py"


def _claims(root: Path, stamp: _git.Stamp, card: int) -> bool:
    """Whether ``stamp`` is a claim of card ``card`` as ``quill claim`` makes one
    (:func:`_git.claim`): a commit of one parent whose whole change against it writes the
    card's marker.

    Raises:
        tools.ci.gitcmd.GitError: When git cannot read the commit's change.
    """
    if len(stamp.parents) != 1:
        return False
    written = _git.changes(root, stamp.parents[0], stamp.sha)
    return [(entry.path, entry.blob is not None) for entry in written] == [
        (_git.marker(card), True)]


def work(root: Path, head: str, card: int) -> list[_git.Stamp]:
    """Each of the claim at ``head``'s own commits held to naming its task (the module's
    list), oldest first: neither a merge, nor a claim of card ``card`` nor a commit one no
    other grew from was made on, and its tree holding :data:`HOOK`.

    Raises:
        tools.ci.gitcmd.GitError: When git cannot read the claim's commits.
    """
    own = [stamp for stamp in _git.stamps(root, head) if len(stamp.parents) < 2]
    claims = {stamp.sha for stamp in own if not stamp.tasks and _claims(root, stamp, card)}
    first = [sha for sha in claims
             if not any(other != sha and is_ancestor(root, other, sha) for other in claims)]
    return [stamp for stamp in reversed(own) if stamp.sha not in claims
            and not any(is_ancestor(root, stamp.sha, sha) for sha in first)
            and _git.blob_at(root, stamp.sha, HOOK) is not None]
