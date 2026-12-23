"""Quill's one public door: each name another package reads from quill's private modules.

``shekel-private-module-import`` refuses another package's import of a private module,
so a name another package must read is re-exported here, and this module holds no logic
and no name of its own (the shape of the plan gate's one door, ``registries.py``, ruling
``balance:R-BAL244``, until step X-cx's S3b deleted the gate; this door decided by the
coordinator under ruling
``balance:R-BAL207``, 2026-10-13, as ``plan_labels``, and renamed when the release
tool's card reader joined it, 2026-10-14).  ``quill.py`` is a public module and is
imported directly, never through here.

Each name, and who reads it:

- ``MARKERS``, ``card_of``, ``markers_in``, ``merged_tree``, ``MarkerConflict``,
  ``changes`` and ``marker_changes``: ``tools/release._cards``, for what a release changes
  in the ship markers (ruling ``balance:R-BAL359``; step X-cx's M3): the tree a release of
  a cut into ``main`` leaves production running, and the error saying it conflicts on a
  marker (an earlier cut offered in the release's place is refused for one, never the
  whole release judged on nothing: M3's review, its 1), the cards a tree's markers name,
  the entries under :data:`MARKERS` that differ between two trees, and the commits of a
  range that changed each marker, by quill's one reading of each.
- ``Named``, ``STEP`` and ``FINDING``, and ``card_named``: ``tools/release._cards``, for each
  card's id, its kind and its number, as the report and its refusals name it, and for the reading
  of a card named on the command line (``_names``; ruling#5033).
- ``changed``: ``tools/release._changes``, for what a release, and each pull request's own
  change, changes of what production runs, by CI's write rule's one reading of it
  (``_production``; rulings ``balance:R-BAL362`` and ``R-BAL400``).  ``IgnoreFileError``:
  ``tools/release.release``, which reports an ignore file holding a pattern Docker refuses as
  a listing made of nothing, and its tests.
- ``versions_moved`` and ``Moved``: ``tools/release._changes``, for the versions a release moves
  in the files that pin versions, each side read by the lock reader and the line patterns the
  landing check reads a move with (``_versions``; ruling#2351).  ``NotVersions``:
  ``tools/release.release``, which reports a pinned file it cannot read (a lock that is no TOML,
  a link) as a listing made of nothing, and its tests; ``tools/update.due`` and
  ``tools/update.release_told`` too, as a read each failed.  ``versions_waiting`` and ``Moved``,
  and ``fetch``, which each reads the two tips with first: ``tools/update.due`` and
  ``tools/update.release_told``, for the versions a release of ``dev`` would move, which each
  tells the developer (ruling#2829).  ``changed_outside``: ``tools/release._changes`` again,
  for the files ``versions_moved`` reads for the versions a release moves outside production
  (``_production``; ruling#2876).
- ``lock_change``, ``LockChange``, ``lock_unversioned``, ``ceiling``, ``Move`` and ``LOCK``:
  ``tools/update.refresh``, the Monday lock refresh, which holds back each package whose
  move needs a card (a move across a major, below its next major; a move changing what the
  package needs, at its version) and judges its lock by the landing check's own walk
  before any pull request carries it (``_versions``; ruling#2351, ruling#2450,
  ruling#2490).
  ``lock_moves`` and ``canonical``: ``tools/update.refresh`` again, for what each new major
  it prepares as a change of its own moves, from a lock made with ``pyproject.toml`` edited,
  which ``lock_change`` refuses (ruling#2450), and for the package each requirement of
  ``pyproject.toml`` names, by PEP 503's one reading of a project's name.  ``lock_pins``:
  ``tools/update.publishing``, for the release of a package a held-back change proposes in
  the lock it carries, the change's own and a closed pull request's head's, by the reading
  ``pinned`` makes of a lock (ruling#2774, ruling#2776); ``tools/update.install`` too, for
  the name of every package a lock holds, to ask uv to install one alone (step#4406).
- ``unversioned_between`` and ``Reason``: ``tools/update.judge``, the daily update queue's rules,
  which puts a bot's pull request in the merge queue only when the landing check's own walk finds
  its trial merge moves pinned versions alone, none across a major, over every file it changes,
  and tells the plan tracker each thing one waits for a card on, as each reason names it
  (``_versions``; ruling#2449, ruling#2450).  ``GitHub``, ``paged`` and ``reading``:
  ``tools/update.queue``, the queue on GitHub, for its reads and writes of the repository's pull
  requests under the update App's token, through quill's one HTTP path to GitHub, its one walk of
  a GraphQL connection and its naming of the read a failure cut short.  ``GitHub`` and
  ``reading``: ``tools/release._updates`` too, for its read of the update workflow's runs with no
  credential (ruling#2351).
- ``GitHubError``: ``tools/release.release``, which reports a failed read of the update
  workflow's runs (``_updates``) as a release judged on nothing; ``described``, by which it
  prints any failure that judges nothing, as every printer of one does: one line, naming the read
  it cut short (step#1809).  ``GitHubError`` and ``described``: ``tools/update.queue`` too, for a
  read or a write GitHub refused; ``described``: ``tools/update.judge``, ``tools/update.due`` and
  ``tools/update.release_told`` too, for a read or a write that failed.
- ``fetch``, ``markers_in``, ``instant`` and ``described``: ``tools/update.scan_alerts``, the
  daily image scan's command, for its one fetch of ``dev`` and ``main`` (ruling#3970), the
  cards whose ship marker the tree of the image's commit holds (its alerts' ``in_image``), the
  instant its alerts name, and the one line it says a failure in.  ``markers_in`` and
  ``instant``: ``tools/update.workflow_audit`` too, the daily workflow audit's command, for the
  cards whose ship marker the audited commit holds and the instant its alerts name.
"""
from __future__ import annotations

from tools.quill._exits import described
from tools.quill._git import (
    MARKERS,
    MarkerConflict,
    card_of,
    changes,
    fetch,
    instant,
    marker_changes,
    markers_in,
    merged_tree,
)
from tools.quill._github import GitHub, GitHubError, paged, reading
from tools.quill._names import FINDING, STEP, Named, card_named
from tools.quill._production import IgnoreFileError, changed, changed_outside
from tools.quill._versions import (
    LOCK,
    LockChange,
    Move,
    Moved,
    NotVersions,
    Reason,
    canonical,
    ceiling,
    lock_change,
    lock_moves,
    lock_pins,
    lock_unversioned,
    unversioned_between,
    versions_moved,
    versions_waiting,
)

__all__ = [
    "FINDING",
    "LOCK",
    "MARKERS",
    "STEP",
    "GitHub",
    "GitHubError",
    "IgnoreFileError",
    "LockChange",
    "MarkerConflict",
    "Move",
    "Moved",
    "Named",
    "NotVersions",
    "Reason",
    "canonical",
    "card_named",
    "card_of",
    "ceiling",
    "changed",
    "changed_outside",
    "changes",
    "described",
    "fetch",
    "instant",
    "lock_change",
    "lock_moves",
    "lock_pins",
    "lock_unversioned",
    "marker_changes",
    "markers_in",
    "merged_tree",
    "paged",
    "reading",
    "unversioned_between",
    "versions_moved",
    "versions_waiting",
]
