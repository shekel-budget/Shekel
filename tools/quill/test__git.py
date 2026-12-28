"""How the ship markers are read from git (:mod:`tools.quill._git`; ruling
``balance:R-BAL359``), over throwaway repositories under pytest's tmp_path, each with a real bare
``origin`` (:func:`_origin`), so the fetch runs as git runs it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from tools.ci import scratch
from tools.ci.gitcmd import GitError
from tools.ci.scratch import commit as _commit
from tools.ci.scratch import commit_files as _files
from tools.ci.scratch import point_dev as _dev
from tools.ci.scratch import run as _run
from tools.quill import _git, _names


@pytest.fixture(name="repo")
def _repo(tmp_path):
    """An empty repository under tmp_path (never a real checkout)."""
    return scratch.repository(tmp_path)


def _origin(work):
    """A bare ``origin`` for ``work`` (:func:`scratch.with_origin`), holding ``dev`` and
    ``main`` at one base commit that ``work`` has fetched; the base's sha."""
    base = _files(work, _commit(work, "root"), "base", {"README": "base\n"})
    scratch.with_origin(work, base)
    return base


def _push(work, sha, branch):
    """Point ``origin``'s ``branch`` at ``sha``, forced, as a merge or a push would."""
    _run(work, "push", "--quiet", "--force", "origin", f"{sha}:refs/heads/{branch}")


def _merge(work, tree_of, *parents, message="merge"):
    """A merge of ``parents`` whose tree is ``tree_of``'s, written as a resolution would
    write it, whatever its parents hold; its sha."""
    tree = _run(work, "rev-parse", f"{tree_of}^{{tree}}")
    return _run(work, "commit-tree", tree, *[arg for parent in parents for arg in ("-p", parent)],
                "-m", message)


def _marker(number, when="2026-10-19T13:00:00Z"):
    """``{plan/ships/<number>: its line}``, a marker as a claim writes it."""
    return {_names.marker(number): f"claimed {when}\n"}


def _shipped(work, tips=_git.TIPS):
    """What the merge of ``tips`` (``dev`` and ``main`` unless named) says shipped, as the
    release tool reads it: the cards whose markers it holds, and each other entry there."""
    return _git.markers_in(work, _git.merged_tree(work, tips))


def _changes_of(work, number):
    """Each change the walk of ``dev``'s and ``main``'s history lists of card ``number``'s
    marker, newest first: its status, its commit and that commit's subject."""
    return [(change.entry.status, change.sha, change.subject)
            for change in _git.marker_changes(work) if change.entry.path == _names.marker(number)]


def test_what_shipped_is_the_merge_of_dev_and_main(repo):
    """R-BAL359: a hotfix's marker on ``main`` counts before ``main`` is merged into ``dev``; a
    marker ``dev`` deleted (a revert) is unshipped before the release; anything under
    ``plan/ships/`` that is no card's marker is named apart, never a card."""
    base = _origin(repo)
    both = _files(repo, base, "five shipped", _marker(5))
    _push(repo, both, "dev")
    _push(repo, both, "main")
    dev = _files(repo, both, "revert five, ship seven, and two strays",
                 {_names.marker(5): None, **_marker(7),
                  "plan/ships/notes": "x\n", "plan/ships/8/inner": "x\n"})
    _push(repo, dev, "dev")
    _push(repo, _files(repo, both, "hotfix nine", _marker(9)), "main")
    _git.fetch(repo)
    assert _shipped(repo) == ({7, 9}, ("plan/ships/8/inner", "plan/ships/notes"))


def test_every_card_a_marker_ever_named_is_read_after_its_revert(repo):
    """The records-only door (the landing check's rule 6) passes no card ever marked before,
    so the cards whose marker any commit on ``dev`` or ``main`` ever touched are read: a
    reverted one with them, an entry that is no card's marker never."""
    base = _origin(repo)
    shipped = _files(repo, base, "ship five and a stray", {**_marker(5),
                                                           "plan/ships/notes": "x\n"})
    _push(repo, _files(repo, shipped, "Revert five", {_names.marker(5): None}), "dev")
    _push(repo, _files(repo, base, "hotfix nine", _marker(9)), "main")
    _git.fetch(repo)
    assert _shipped(repo)[0] == {9}
    assert _git.ever_marked(repo) == {5, 9}


def _shipped_then_reverted_then_merged_in(work, base):
    """M1's review H1 (a): card 5 lands on dev and is reverted there; card/9, which merged
    dev in to update itself, lands after.  The landing merge matches card/9's side on
    ``plan/ships/``, so git's default walk followed that side alone."""
    five = _files(work, base, "claim plan#5", {**_marker(5), "five": "x\n"})
    landed = _merge(work, five, base, five)
    nine = _files(work, base, "claim plan#9", _marker(9))
    reverted = _files(work, landed, "Revert plan#5", {_names.marker(5): None, "five": None})
    updated = _files(work, reverted, "nine's tree", _marker(9))
    side = _merge(work, updated, nine, reverted, message="Merge dev into card/9")
    _push(work, _merge(work, updated, reverted, side, message="Merge card/9"), "dev")
    return 5


def _hotfix_reverted_on_main_then_released(work, base):
    """H1 (b): hotfix 700 lands on main and is reverted there; a release of dev (shipping
    12) merges after."""
    hotfix = _files(work, base, "claim plan#700", _marker(700))
    reverted = _files(work, hotfix, "Revert plan#700", {_names.marker(700): None})
    dev = _files(work, base, "dev work", {"code": "d\n", **_marker(12)})
    _push(work, dev, "dev")
    _push(work, _merge(work, dev, reverted, dev, message="release"), "main")
    return 700


def _a_resolution_drops_a_side_marker(work, base):
    """H1 (c): a merge resolution keeps none of the side that added card 5's marker."""
    work_side = _files(work, base, "feature", {"code": "f\n"})
    five = _files(work, base, "claim plan#5", _marker(5))
    evil = _merge(work, work_side, work_side, five, message="merge dev into feature")
    _push(work, _merge(work, work_side, five, evil, message="Merge feature"), "dev")
    return 5


def _a_resolution_alone_adds_and_another_deletes(work, base):
    """A marker no commit of one parent ever held: one merge's resolution added card 6's,
    another's deleted it -- the case ``--full-history`` alone misses (measured)."""
    side = _files(work, base, "side", {"code": "s\n"})
    added = _merge(work, _files(work, side, "tree", _marker(6)), base, side, message="add")
    other = _files(work, base, "other", {"other": "o\n"})
    dropped = _files(work, added, "tree", {_names.marker(6): None, "other": "o\n"})
    _push(work, _merge(work, dropped, added, other, message="drop"), "dev")
    return 6


@pytest.mark.parametrize("history", [
    _shipped_then_reverted_then_merged_in, _hotfix_reverted_on_main_then_released,
    _a_resolution_drops_a_side_marker, _a_resolution_alone_adds_and_another_deletes])
def test_every_marker_any_commit_held_is_read_however_the_merges_hide_it(repo, history):
    """M1's review H1: git's default walk lost three of these cards.  The one walk of the
    markers' history lists each one's changes, so ``ever_marked`` names it, and the card is
    not shipped now."""
    number = history(repo, _origin(repo))
    _git.fetch(repo)
    assert number not in _shipped(repo)[0]
    assert number in _git.ever_marked(repo)
    assert _changes_of(repo, number)


def test_a_marker_moved_to_another_name_reads_deleted_and_added(repo):
    """Read with no rename detection (git's own default finds one): card 5's marker moved to
    card 6's name is 5 deleted and 6 added, so the walk names 6, which shipped only through
    the move."""
    five = _files(repo, _origin(repo), "claim plan#5", _marker(5))
    moved = _files(repo, five, "move", {_names.marker(5): None, **_marker(6)})
    _push(repo, moved, "dev")
    _git.fetch(repo)
    assert _shipped(repo)[0] == {6}
    assert _git.ever_marked(repo) == {5, 6}
    assert _changes_of(repo, 5) == [("D", moved, "move"), ("A", five, "claim plan#5")]
    assert _changes_of(repo, 6) == [("A", moved, "move")]


def test_a_marker_named_with_a_leading_zero_is_no_cards(repo):
    """``plan/ships/007`` names no card (a card's number has no leading zero): it is named
    apart, never card 7, shipped or ever marked."""
    _push(repo, _files(repo, _origin(repo), "zero", {"plan/ships/007": "claimed x\n"}), "dev")
    _git.fetch(repo)
    assert _shipped(repo) == (frozenset(), ("plan/ships/007",))
    assert not _git.ever_marked(repo)


def test_a_fetch_brings_what_another_clone_pushed_to_dev_and_main(repo):
    """M1's review M2: dev and main move on GitHub, so what this clone reads is what its own
    fetch brings, dev's marker and main's, each held by a commit it never made."""
    _origin(repo)
    other = scratch.elsewhere(repo)
    base = _run(other, "rev-parse", _git.tracking(_git.DEV))
    _run(other, "push", "--quiet", "origin", f"{_files(other, base, 'dev', _marker(5))}:dev",
         f"{_files(other, base, 'hotfix', _marker(9))}:main")
    assert _run(repo, "rev-parse", _git.tracking(_git.DEV)) == base
    assert not _shipped(repo)[0]
    _git.fetch(repo)
    assert _shipped(repo)[0] == {5, 9}


def test_a_marker_deleted_beside_an_identical_one_added_is_no_rename(repo):
    """M1's review L1: two markers claimed in the same second hold the same line.  Dev
    deleting 5 and adding 6 is no rename of 5, so main's change to 5 is the conflict it is,
    never carried silently into 6."""
    base = _files(repo, _origin(repo), "five", _marker(5))
    _push(repo, _files(repo, base, "dev", {_names.marker(5): None, **_marker(6)}), "dev")
    _push(repo, _files(repo, base, "main", _marker(5, "2026-10-20T09:30:00Z")), "main")
    _git.fetch(repo)
    with pytest.raises(GitError, match="conflict on plan/ships/5"):
        _shipped(repo)


def test_a_conflict_on_a_marker_refuses_to_answer_and_one_elsewhere_does_not(repo):
    """Two claims' markers for one card meeting in the merge leave its record unknown, so
    ``merged_tree`` refuses; a conflict in code only leaves every marker readable."""
    base = _origin(repo)
    _push(repo, _files(repo, base, "dev", {"README": "dev\n", **_marker(4)}), "dev")
    _push(repo, _files(repo, base, "main", {"README": "main\n", **_marker(6)}), "main")
    _git.fetch(repo)
    assert _shipped(repo)[0] == {4, 6}
    _push(repo, _files(repo, base, "main again", _marker(4, "2026-10-20T09:30:00Z")), "main")
    _git.fetch(repo)
    with pytest.raises(GitError, match="conflict on plan/ships/4"):
        _shipped(repo)


def test_a_merge_names_each_marker_that_conflicts_and_only_merged_tree_refuses_it(repo):
    """``merge`` answers every merge, naming each marker that conflicts and no other path:
    dev changes card 7's line and main deletes it (each also changing the README), and the
    tree holds dev's line where the two conflict, which is no settled record, so
    ``merged_tree`` refuses it."""
    base = _files(repo, _origin(repo), "seven", _marker(7))
    dev = _files(repo, base, "dev", {"README": "dev\n", **_marker(7, "2026-10-20T09:30:00Z")})
    main = _files(repo, base, "main", {"README": "main\n", _names.marker(7): None})
    merged = _git.merge(repo, (dev, main))
    assert (merged.tips, merged.conflicts) == ((dev, main), (_names.marker(7),))
    assert _run(repo, "rev-parse", f"{merged.tree}:{_names.marker(7)}") == _run(
        repo, "rev-parse", f"{dev}:{_names.marker(7)}")
    with pytest.raises(_git.MarkerConflict, match="conflict on plan/ships/7") as raised:
        _git.merged_tree(repo, (dev, main))
    assert raised.value.paths == (_names.marker(7),)


def test_a_file_meeting_a_directory_at_a_marker_is_named_by_its_path(repo):
    """L1's review, its L1: dev changes card 7's line and main makes ``plan/ships/7`` a
    directory.  git lists that conflict under the name of the file it moved aside,
    ``<path>~<tip>``, the tip as given; the merge names it by its path, however each tip is
    spelled and whichever side holds the file."""
    base = _files(repo, _origin(repo), "seven", _marker(7))
    dev = _files(repo, base, "dev", _marker(7, "2026-10-20T09:30:00Z"))
    main = _files(repo, _files(repo, base, "main", {_names.marker(7): None}), "a directory",
                  {"plan/ships/7/x": "x\n"})
    _push(repo, dev, "dev")
    _push(repo, main, "main")
    _git.fetch(repo)
    for tips in ((dev, main), (main, dev), _git.TIPS, tuple(reversed(_git.TIPS))):
        assert _git.merge(repo, tips).conflicts == (_names.marker(7),), tips


def test_blob_at_reads_a_file_and_nothing_else(repo):
    """The blob of the file at a path; None where nothing is, where a directory is, and
    where a submodule's commit (a gitlink) is."""
    base = _files(repo, _origin(repo), "files", {**_marker(5), "plan/ships/6/inner": "x\n"})
    _run(repo, "update-index", "--add", "--cacheinfo", f"160000,{base},{_names.marker(7)}")
    _run(repo, "commit", "--quiet", "-m", "a gitlink")
    tip = _run(repo, "rev-parse", "HEAD")
    assert _git.blob_at(repo, tip, _names.marker(5)) == _run(repo, "rev-parse",
                                                           f"{tip}:{_names.marker(5)}")
    for path in (_names.marker(6), _names.marker(7), _names.marker(8)):
        assert _git.blob_at(repo, tip, path) is None


def test_landings_names_the_commit_on_the_branch_line_that_took_each_line_in(repo):
    """CI's write rule asks through which commit of its OWN line a branch took each marker's
    line in.  Card 212's claim and work land on dev by one merge, which a release brings to
    main by another; dev reverts the card and a fresh claim re-ships it with a new line.
    dev took the first line in through its merge, never through the claim commit beside its
    line (a change merging that commit alone would carry the line without the code); main
    through the release; the card's own branch through its claim; and the revert leaves
    the landing in dev's past, naming the revert as the commit that undid it."""
    base = _origin(repo)
    claimed = _files(repo, base, "claim plan#212", _marker(212))
    work = _files(repo, claimed, "work", {"app.py": "212\n"})
    landed = _merge(repo, work, base, work, message="Merge card/212")
    released = _merge(repo, landed, base, landed, message="release")
    reverted = _files(repo, landed, "Revert plan#212", {_names.marker(212): None, "app.py": None})
    again = _files(repo, reverted, "claim plan#212 again", _marker(212, "2026-10-21T08:00:00Z"))
    first, second = (_run(repo, "rev-parse", f"{sha}:{_names.marker(212)}")
                     for sha in (claimed, again))
    assert first != second
    path = _names.marker(212)
    assert _git.landings(repo, again) == {(path, second): (_git.Took(again, None),),
                                          (path, first): (_git.Took(landed, reverted),)}
    assert _git.landings(repo, released) == {(path, first): (_git.Took(released, None),)}
    assert _git.landings(repo, work) == {(path, first): (_git.Took(claimed, None),)}
    assert not _git.landings(repo, base)


def test_the_walk_names_each_blob_before_and_passes_over_merges_when_asked(repo):
    """Each change the walk lists names the blob its entry held before it (``was``): none
    for an add, the line for a delete.  Asked for commits of one parent alone, it passes over
    a merge, even one whose resolution alone deleted a marker, and lists a plain delete
    (CI's landing check, R-BAL391)."""
    base = _origin(repo)
    claimed = _files(repo, base, "claim plan#5 and plan#6", {**_marker(5), **_marker(6)})
    five, six = (_names.marker(number) for number in (5, 6))
    lines = {path: _run(repo, "rev-parse", f"{claimed}:{path}") for path in (five, six)}
    dropped = _merge(repo, _files(repo, claimed, "drop 5", {five: None}), claimed, base,
                     message="a merge dropping plan#5")
    plain = _files(repo, dropped, "Revert plan#6", {six: None})
    found = {flag: [(change.sha, change.entry.status, change.entry.path, change.was)
                    for change in _git.marker_changes(repo, (plain, f"^{base}"), no_merges=flag)]
             for flag in (False, True)}
    added = [(claimed, "A", five, None), (claimed, "A", six, None)]
    assert found[False] == [(plain, "D", six, lines[six]), (dropped, "D", five, lines[five]),
                            *added]
    assert found[True] == [(plain, "D", six, lines[six]), *added]


def test_a_merge_git_cannot_make_is_a_failure_naming_what_git_said(repo):
    """finding#4283: git answers a tip it cannot merge with exit 1, as it answers a conflict,
    and prints nothing, so ``merge`` says it failed and why, and never reads a tree from it."""
    base = _origin(repo)
    with pytest.raises(GitError, match="origin/none.*not something we can merge"):
        _git.merge(repo, (base, "refs/remotes/origin/none"))


#: Subjects holding a character git keeps in one and a reader could split a record at, each with
#: how ``_git`` reads it back: text mode reads a carriage return as a newline.  The last holds a
#: whole raw diff line naming a marker its commit never touched.
_ODD_SUBJECTS = {
    "a start of heading": ("one\x01Two", "one\x01Two"),
    "a start of text": ("one\x02Two", "one\x02Two"),
    "a carriage return": ("one\rTwo", "one\nTwo"),
    "a forged change": (
        f"one\r:000000 100644 {'0' * 40} {'a' * 40} A\tplan/ships/99",
        f"one\n:000000 100644 {'0' * 40} {'a' * 40} A\tplan/ships/99"),
}


@pytest.mark.parametrize(("subject", "read"), _ODD_SUBJECTS.values(), ids=_ODD_SUBJECTS)
def test_no_character_of_a_subject_moves_a_commits_changes(repo, subject, read):
    """finding#4284: whatever its subject holds, each commit's changes are read under its own
    sha, none is lost and none is added, the commits beside it in the walk among them."""
    base = _origin(repo)
    five = _files(repo, base, "claim plan#5", _marker(5))
    odd = _files(repo, five, subject, {**_marker(6), **_marker(7)})
    seven = _files(repo, odd, "Revert plan#7", {_names.marker(7): None})
    assert [(change.sha, change.subject, change.entry.status, change.entry.path)
            for change in _git.marker_changes(repo, (seven, f"^{base}"))] == [
        (seven, "Revert plan#7", "D", _names.marker(7)),
        (odd, read, "A", _names.marker(6)), (odd, read, "A", _names.marker(7)),
        (five, "claim plan#5", "A", _names.marker(5))]


def test_changes_names_every_entry_at_any_path_with_its_blob_and_no_rename(repo):
    """The change between two commits, at every path: a marker deleted beside an identical
    one added reads as both (a rename read would name one entry), a changed file names its
    new blob, a deleted one none; no change, no entry."""
    base = _origin(repo)
    one = _files(repo, base, "one", {**_marker(5), "app.py": "a\n"})
    two = _files(repo, one, "two", {_names.marker(5): None, **_marker(6), "app.py": "b\n",
                                    "README": None})
    assert set(_git.changes(repo, one, two)) == {
        _git.Entry("D", _names.marker(5), None), _git.Entry("D", "README", None),
        _git.Entry("A", _names.marker(6), _run(repo, "rev-parse", f"{two}:{_names.marker(6)}")),
        _git.Entry("M", "app.py", _run(repo, "rev-parse", f"{two}:app.py"))}
    assert not _git.changes(repo, two, two)
    assert set(_git.changes(repo, one, two, _git.MARKERS)) == {
        _git.Entry("D", _names.marker(5), None),
        _git.Entry("A", _names.marker(6), _run(repo, "rev-parse", f"{two}:{_names.marker(6)}"))}
    assert _git.changes(repo, one, _run(repo, "rev-parse", f"{two}^{{tree}}"), "README") == (
        _git.Entry("D", "README", None),)


def test_markers_in_reads_one_trees_markers_and_names_each_other_entry(repo):
    """A tree's markers, a commit naming its own: each card whose marker file it holds, and
    the path of every other entry under the markers' directory, which no card is."""
    base = _origin(repo)
    one = _files(repo, base, "one", {**_marker(5), **_marker(12), "plan/ships/notes": "x\n",
                                     "plan/ships/8/inner": "y\n", "app.py": "a\n"})
    assert _git.markers_in(repo, one) == (frozenset({5, 12}),
                                          ("plan/ships/8/inner", "plan/ships/notes"))
    tree = _run(repo, "rev-parse", f"{one}^{{tree}}")
    assert _git.markers_in(repo, tree) == _git.markers_in(repo, one)
    assert _git.markers_in(repo, base) == (frozenset(), ())


def test_lines_in_reads_each_markers_line_beside_the_entries_markers_in_names(repo):
    """The one reading of a tree's markers, with each card's line (its blob): two claims'
    lines differ, and every other entry under the markers' directory is named as
    :func:`_git.markers_in` names it."""
    base = _origin(repo)
    one = _files(repo, base, "one", {**_marker(5), **_marker(12, "2026-10-21T08:00:00Z"),
                                     "plan/ships/notes": "x\n", "app.py": "a\n"})
    lines, strays = _git.lines_in(repo, one)
    assert lines == {number: _run(repo, "rev-parse", f"{one}:{_names.marker(number)}")
                     for number in (5, 12)}
    assert lines[5] != lines[12]
    assert strays == ("plan/ships/notes",) == _git.markers_in(repo, one)[1]
    assert _git.lines_in(repo, base) == ({}, ())


@pytest.mark.parametrize(("path", "card"), [
    ("plan/ships/7", 7), ("plan/ships/1234", 1234), ("plan/ships/07", None),
    ("plan/ships/9223372036854775807", 2**63 - 1), ("plan/ships/9223372036854775808", None),
    ("plan/ships/0", None), ("plan/ships/notes", None), ("plan/ships/8/inner", None),
    ("plan/ships", None), ("plan/shipsX/7", None), ("docs/plan/ships/7", None)])
def test_a_path_names_a_cards_marker_only_as_plan_ships_and_its_number(path, card):
    """A marker is the file ``plan/ships/<card number>``, a number the plan can hold (at most
    2^63 - 1, ruling#4288), and nothing else is one."""
    assert _git.card_of(path) == card


@pytest.mark.parametrize("digits", [20, 4_301, 10_000])
def test_a_number_of_twenty_digits_or_more_names_no_card_however_long(digits):
    """A card number has at most 19 digits (2^63 - 1, ruling#4288), so a run of 20 or
    more names no card in a marker's name, a claim's branch or a task's trailer, however long:
    ``int()`` would refuse one past 4,300 digits with a ``ValueError``."""
    number = "1" + "0" * (digits - 1)
    assert _git.card_of(f"plan/ships/{number}") is None
    assert _git.claimed_card(f"card/{number}") is None
    assert _git.task_named(f"plan#{number}") is None


@pytest.mark.parametrize(("branch", "card"), [
    ("card/12", 12), ("card/9223372036854775807", 2**63 - 1), ("card/9223372036854775808", None),
    ("card/012", None), ("card/x", None), ("card/12/x", None),
    ("card/", None), ("cards/12", None), ("feat/card/12", None)])
def test_a_branch_is_a_cards_claim_only_as_card_and_its_number(branch, card):
    """A claim is the branch ``card/<card number>``, a number the plan can hold
    (ruling#4288), and no other name is one."""
    assert _git.claimed_card(branch) == card


@pytest.mark.parametrize(("branch", "card"), [
    ("released/12/20261019T130000Z", 12), ("released/9223372036854775808/x", None),
    ("released/012/x", None), ("released/12", None),
    ("released/12/", None), ("released/x/y", None), ("card/12", None),
    ("feat/released/12/x", None)])
def test_a_branch_keeps_a_released_claim_only_as_released_its_number_and_when(branch, card):
    """A released claim's work is kept on ``released/<card number>/<when>``, and no other
    name is one."""
    assert _git.released_card(branch) == card


def test_ever_claimed_reads_every_claim_and_released_claim_the_tracking_refs_name(repo):
    """A live claim and a released one each name their card; a branch of another shape, a
    local branch and a tag name none."""
    base = _origin(repo)
    for ref in ("refs/remotes/origin/card/12", "refs/remotes/origin/released/13/20261019T1300Z",
                "refs/remotes/origin/card/x", "refs/remotes/origin/released/14",
                "refs/remotes/origin/cards/15", "refs/heads/card/16", "refs/tags/card/17"):
        _run(repo, "update-ref", ref, base)
    assert _git.ever_claimed(repo) == {12, 13}


def test_what_shipped_is_read_of_the_two_tips_named(repo):
    """The landing check reads what will have shipped once a pull request's merge and the
    other branch meet: the merge of the commit and main it names, never dev and main."""
    base = _origin(repo)
    _push(repo, _files(repo, base, "hotfix", _marker(9)), "main")
    change = _files(repo, base, "claim plan#5", _marker(5))
    _git.fetch(repo)
    assert _shipped(repo)[0] == {9}
    assert _shipped(repo, (change, _git.tracking(_git.MAIN)))[0] == {5, 9}


def test_a_sentence_names_a_branch_and_a_commit_short():
    """The landing check's sentences name a tip by it: a remote-tracking branch as a person
    writes it, a commit by its first twelve characters."""
    assert _git.shown("refs/remotes/origin/dev") == "origin/dev"
    assert _git.shown("0123456789abcdef0123456789abcdef01234567") == "0123456789ab"


def test_an_instant_is_written_in_utc_to_the_second():
    """The scan alerts and the daily workflow audit name when they ran by it, whatever offset
    the clock they read was in: 9:30:15 PM at -05:00 is 2:30:15 the next morning in UTC."""
    evening = datetime(2026, 12, 27, 21, 30, 15, 999_999, tzinfo=timezone(timedelta(hours=-5)))
    assert _git.instant(evening) == "2026-12-28T02:30:15Z"


@pytest.mark.parametrize("kind", ["tag", "branch"])
def test_a_reference_named_like_dev_does_not_stand_in_for_it(repo, kind):
    """Git resolves the short name ``origin/dev`` to a tag or a local branch of that name
    before the remote-tracking branch, and CI's checkout fetches every tag.  ``dev`` is read by
    its full name (:func:`tools.ci.gitcmd.tracking`), so one holding another marker changes
    nothing: not what shipped, not the markers' history, not which commits are a claim's own.
    The control: the short name IS shadowed."""
    base = _origin(repo)
    five = _files(repo, base, "claim plan#5", _marker(5))
    _push(repo, five, "dev")
    _git.fetch(repo)
    six = _files(repo, five, "claim plan#6", _marker(6))
    _run(repo, kind, _git.DEV, six)
    assert _run(repo, "rev-parse", _git.DEV) == six, "control: the short name is shadowed"
    assert _shipped(repo)[0] == {5}
    assert _git.ever_marked(repo) == {5}
    assert [stamp.sha for stamp in _git.stamps(repo, six)] == [six]


# -- an environment bound to another repository reaches nothing but the directory named ----------

@pytest.mark.parametrize("binding", scratch.BINDINGS)
def test_a_bound_environment_reaches_no_repository_but_the_one_named(binding, tmp_path,
                                                                     monkeypatch):
    """The incident's mechanism replayed onto a sentinel: every write the tests' builder makes
    and every git call this module makes -- the fetch, the merge of the record, its trees, the
    markers' history, the claim's commits and what is in progress on it -- lands in the
    directory named, every answer is that directory's, and the sentinel -- its refs, config,
    HEADs and indexes -- is byte-identical afterwards.  The sentinel is proven bound, and its
    indexes not empty (review cp3 M-1's control), before it is handed over
    (``scratch._prove_bound``).  ``tools.ci.gitcmd``'s own calls, ``is_ancestor`` among them,
    are held the same way in ``tools/ci/test_gitcmd.py``."""
    sentinel, before = scratch.bound_sentinel(tmp_path, binding, monkeypatch.setenv)
    work = scratch.repository(tmp_path, "work")
    base = _origin(work)
    claimed = _files(work, base, "claim plan#3", _marker(3))
    begun = _files(work, claimed, "start plan#4\n\nTask: plan#4", {_git.doing_file(3): "plan#4\n"})
    _run(work, "update-ref", "refs/remotes/origin/card/3", begun)
    line = _run(work, "rev-parse", f"{claimed}:{_names.marker(3)}")
    assert _git.checked_out(work) is None
    assert _git.ever_claimed(work) == {3}
    assert _git.in_progress(work, begun, 3) == 4
    assert [stamp.tasks for stamp in _git.stamps(work, begun)] == [(4,), ()]
    assert _git.blob_at(work, begun, _names.marker(3)) == line
    assert _git.changes(work, base, claimed) == (_git.Entry("A", _names.marker(3), line),)
    _push(work, claimed, "dev")
    _git.fetch(work)
    assert _shipped(work) == ({3}, ())
    assert _changes_of(work, 3) == [("A", claimed, "claim plan#3")]
    assert _git.ever_marked(work) == {3}
    assert _git.landings(work, claimed) == {(_names.marker(3), line): (_git.Took(claimed, None),)}

    assert scratch.sentinel_state(sentinel) == before
