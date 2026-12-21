"""Which cards a release carries, whether each moves money, and which deploy-together
groups each is under: the release tool's card reader (step X-cx's
L9a-1b, T-a a1; rulings ``balance:R-BAL287`` - ``R-BAL289``), read from the ship markers
since step X-cx's M3 (ruling ``R-BAL359``), and from the plan through the plan server's
``release-cards`` read since plan#4309 (ruling plan#4303).

**What a release carries is git's answer, read from the ship markers**: card N shipped
when its marker ``plan/ships/N`` is in the tree (``tools/quill/_git.py``).  A release of
``cut`` into ``base`` leaves production running the tree of their merge, as the release's
own merge into ``main`` writes it (:func:`tools.quill.door.merged_tree`: a marker that
conflicts in it refuses to judge), and it carries each card whose marker that tree adds
(shipped), changes (shipped again after an undo: every claim writes a new line) or deletes
(UNDONE), against ``base``'s: the NET change, so a card shipped and undone inside one
window was in production on neither side and is not carried, and one undone that
production held is carried and judged by the same rules as a ship, since it changes what
production runs as much (the report ruled as ``R-BAL359``, its s.10, refining
``R-BAL288``).  Against the merge and not the cut alone, so a hotfix on ``main`` the cut
lacks reads as no undo.  Production holds ``base``'s markers before the release and the
merge's after it, by quill's one reading of a tree (:func:`tools.quill.door.markers_in`),
which also says which changed entries are markers at all; a
card's commits are those of ``<base>..<cut>`` that changed its marker, by quill's one walk
(:func:`tools.quill.door.marker_changes`): its claim and the merge that landed it.

**What the plan says of those cards is the plan server's answer** (ruling plan#4303): its
``release-cards`` read (the tracker's ``server/release_cards.py``), run as the installed
client runs it (:func:`ask`), takes the cards the release names and the cards production holds
after its cut, git's facts sent with the read, and answers by the plan's own rules
(``server/state.py``), so each rule has one home and this reader keeps no copy of one.  It
answers each card's kind; for a step or a finding, whether its own moves-money label marks
it (R-BAL287: split or not, never a leaf's or a parent's, a label no tick rewrites, so a card
keeps its flag after it ships) and its line up, the card and each step above it, nearest
first, for a finding from its owner, the one step it belongs to (ruling ``R-BAL395``), so one
with no owner is under no step; each deploy-together group on those lines with a step below
it, with every step below it, read down the steps each splits into, and its leaves, the
steps below it that are work; and which of those steps and named cards will never ship
(dropped, or under a step that was, R-BAL185), read with git's answer of what shipped.  An
answer not of the read's shape judges nothing (:func:`answered`); one of that shape is the
plan's word, so this reader takes a card as work by its money flag and its line as given,
and checks neither against its kind: knowing which kinds ship would be a second home of the
server's rule (ruling plan#4347; step plan#4348 makes the answer say each fact once).

**A group is a card labelled deploy-together**, and **after a release that touches a
group, production holds it wholly or not at all** (R-BAL288; the coordinator's C', under
R-BAL207, 2026-10-14; only a group the release touches gets a verdict on its members, so
a leaf filed under a group after it was released whole holds back only a release that
touches it).  Its MEMBERS, judged per cut here (:func:`_member`), since each cut holds its
own markers, are the steps below it that production must hold together: each leaf of it
that can still ship (a leaf split again counting as its own leaves); each step below it
that production holds at the cut, whatever the plan now says of it, since its code is in
production and its siblings must not be there without it; and each step below it that
will never ship that production holds at the base, which the release keeps or takes out.
So a step re-planned into leaves that can still ship is a member only while production
holds it at the cut (its leaves are members throughout), and a finding is never one: a fix
the group cannot ship without is a leaf.  A release TOUCHES each group on the line up of a
card it names: the card itself, a step above it, or a finding's owner or a step above that.
A card the release names under a group is a leaf, a step re-planned into leaves since its
marker landed, a step that will never ship, a finding, or the group's own card (the
coordinator, under R-BAL207, 2026-10-14).  A card the release names that will never
ship touches nothing unless production holds it, at the base or at the cut.  A release
touching a group must leave production holding every member or none: a release taking a
whole group out is whole too.

**Nothing hangs below a group unread**: the plan reads every card in one statement
(``server/plan.py``), so a group's steps read down and its cards' lines read up come from
one moment, and a step's parent is always a step (``server/check.py``, the import's
``server/import_rules.py``; ruling plan#4341 asks the plan's schema to hold it too), so no
step sits below a group under a card the walk down does not read.  The plan has no filing
state either (a card is filed in one write), so no step is left out of a group's leaves
while it is filed (finding plan#4294).  The two checks that refused a torn read and a step
hung under a card that is no step guarded GitHub's tracker, and went with it (plan#4309);
so did the two that refused a finding with no one owner (two blockers, or one outside the
tracker) and a card of no type, since the plan keys a finding's ``owner`` row on its card,
its owner a card the plan holds, and holds every card's ``kind`` NOT NULL, checked against
its five kinds (the tracker's ``server/migrations/0001_plan.sql``).

**No refusal of a group is permanent.**  A refusal names each member the release lacks
(missing, or taken out by it) and, when a member will never ship, every member it would
keep; the report's line for the group names every member, carried, released, missing
and undone.  Two ways out stand:

- **Take the group out**: the same release reverts the merge that landed each member it
  would keep (the report's carried and released), and a revert deletes the card's marker
  with its code.  A marker deleted by hand leaves the code in production, which no reader
  here can see (the ruled report's residual 1), so the way out never says "delete the
  marker" (M3's review, its 4).  That leaves production holding none of the
  group, in ONE round by construction: every step below the group that production holds
  at a cut is a member, so with those markers deleted production holds no step below it
  at the new cut.  The plan's drop rules read git's shipped set, so a deleted marker can
  turn a live step dead; the new cut is judged with its own read, and no such change makes
  production hold a step below the group.  Where groups nest, the outer group's way out
  takes the inner one out too.  CI's landing check passes a marker's delete from any
  branch (``tools/quill/landing.py``, its rule 2), so a step production holds, a split one
  included, may be undone and this way out lands.
- **Ship it whole**: a member named as missing or undone that can still ship can ship,
  or ship back.

A member that will never ship leaves by the first way alone, whichever kind it is: no
plan ships it.  After that release production holds it on neither side, so no later
release counts it unless a claim ships it again, and then the same way out stands.  No
card stands in for the leaves it was re-planned into: the delta review of 2026-10-14
built three histories in which such a stand-in, a member never back in production,
refused every later release.  The way out can meet the money rule's cap (a group holding
two money movers comes out in no one release): that is the developer's question, asked
at X-cx's piece L9d.

**No trailer is read**: every one is prose -- an old-form ``<arc>:<id>`` one, a
``plan#N`` one, a value of neither form -- since a marker is the record.  Refusing one
would wedge every release over it, since no check refuses a trailer's shape before it
lands (``R-BAL184``; X-cx's ``m2_plan.md`` s.3).  What the cutover's freeze released,
and how a commit made before it reaches a later release, is stated once, in
:mod:`tools.release._model` (R-BAL287, R-BAL389).

**What it cannot read refuses the release**, and nothing is declared (R-BAL287,
R-BAL289):

- a marker naming a card the plan does not hold, or a card of a kind no commit ships (a
  ruling, a question, a task): read as work it would pass as moving no money.  No command
  of the plan deletes a card, or changes a step's or a finding's kind (a question becoming
  its ruling is its one change of kind), and CI's landing check refuses either marker
  before it lands (its rule 7, the plan server's ``server/landing.py``), so one reaching
  here landed under the GitHub tracker, whose cards a person could delete or retype
  (none of the cards the markers of ``dev`` and ``main`` named on 2026-12-14 was either);
- an entry under ``plan/ships/`` that is no card's marker (a name that is no card number,
  a file in a directory below it, an entry that is no file), which the landing check
  refuses before it lands (its rule 1);
- an earlier cut whose merge with ``base`` conflicts on a marker: what releasing it would
  leave production holding of that card cannot be read, so it is refused, never offered,
  and the release's own cut is judged as ever (M3's review, its 1).  A conflict in the
  merge of the release's own cut and ``base`` judges nothing (exit 2), since nothing
  about that card can be read.

**The plan is read once, at the release's cut** (:func:`read`), and every earlier cut
offered in its place is judged with that read (:func:`carried`).  The read names every
card the window of ANY cut on the cut's first-parent line names: the cuts the release can
offer (:func:`tools.release._model.first_parent_line`, the one list of them), so no
offered cut names a card the read does not hold, by construction.  So it holds a card an
earlier cut shipped and the cut undid, and one a merge's resolution alone put in an
earlier cut's window.  What will never ship is read with what production holds after the
cut, so an earlier cut is judged by the shapes the release's cut gives its steps.
"""
from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from tools.quill.door import (
    FINDING,
    MARKERS,
    STEP,
    MarkerConflict,
    Named,
    card_named,
    card_of,
    changes,
    marker_changes,
    markers_in,
    merged_tree,
)
from tools.release._model import Carried, Group, ReleaseError, Step, first_parent_line

#: The plan server's read of the cards a release names, as the installed client runs it: its
#: inputs read from its standard input, a pipe :func:`ask` writes them to, so they are written
#: to no file (as plan#4280's image scan runs ``quill alert``).
ASK = ("quill", "release-cards", "--inputs-file", "/dev/stdin")
#: The members of the read's answer, and of each card's and each group's entry in it.
_ANSWER = frozenset({"cards", "groups", "never_ships"})
_CARD = frozenset({"card", "kind", "money", "line"})
_GROUP = frozenset({"card", "steps", "leaves"})


@dataclass(frozen=True)
class Cards:
    """What the release's cut knows of the cards its window names, read from the plan once
    (:func:`read`): whether each one that is work, a step or a finding, moves money; each such
    card's line up (itself, the step it splits or, for a finding, its owner, that step's, ...);
    each deploy-together group on those lines with a step below it, with every such step, in
    card order; each such group's leaves, in any state; which of those steps and named cards
    will never ship; and each named card's kind, None for one the plan does not hold."""

    money: Mapping[int, bool]
    lines: Mapping[int, tuple[int, ...]]
    groups: Mapping[int, tuple[int, ...]]
    leaves: Mapping[int, frozenset[int]]
    dropped: frozenset[int]
    kinds: Mapping[int, str | None]


@dataclass(frozen=True)
class _Window:
    """What a release of a cut into a base changes in the ship markers: the cards
    production holds before it (``before``, the base's markers) and after it (``after``,
    the markers of the two's merge); each card whose marker that merge adds, changes or
    deletes against the base (``named``), with the commits of ``<base>..<cut>`` that
    changed that marker, newest first; and each other entry under :data:`MARKERS` it
    changes, by path (``strays``): one whose card's marker is a file on neither side, by
    quill's one reading of a tree (:func:`tools.quill.door.markers_in`)."""

    before: frozenset[int]
    after: frozenset[int]
    named: Mapping[int, tuple[str, ...]]
    strays: tuple[str, ...]


@cache
def _held(root: Path, tree: str) -> frozenset[int]:
    """The cards whose markers ``tree`` holds (a commit names its own), read once per
    tree: the judge passes resolved shas, and a tree id names content that never changes."""
    return markers_in(root, tree)[0]


@cache
def _window(root: Path, base: str, cut: str) -> _Window:
    """What releasing ``cut`` into ``base`` changes in the markers (:class:`_Window`), read
    once per pair: the judge passes resolved shas, which name commits that never change.

    Raises:
        tools.quill.door.MarkerConflict: when a marker conflicts in the merge of the two.
        tools.ci.gitcmd.GitError: when git cannot read the range.
    """
    tree = merged_tree(root, (base, cut))
    before, after = _held(root, base), _held(root, tree)
    commits: dict[int, list[str]] = {}
    for change in marker_changes(root, (f"{base}..{cut}",)):
        number = card_of(change.entry.path)
        if number is not None and change.sha not in commits.setdefault(number, []):
            commits[number].append(change.sha)
    named, strays = {}, []
    for entry in changes(root, base, tree, MARKERS):
        number = card_of(entry.path)
        if number in before | after:
            named[number] = tuple(commits.get(number, ()))
        else:
            strays.append(entry.path)
    return _Window(before, after, named, tuple(strays))


def _offered(root: Path, base: str, cut: str) -> tuple[_Window, frozenset[int]]:
    """The window of releasing ``cut`` into ``base``, and every card the window of any cut
    on its first-parent line names: the cuts the release can offer.  An earlier cut whose
    merge with ``base`` conflicts on a marker adds none, since it is refused for that
    (:func:`carried`).

    Raises:
        tools.quill.door.MarkerConflict: when a marker conflicts in the merge of ``base``
            and ``cut``.
        tools.ci.gitcmd.GitError: when git cannot read the range.
    """
    window, named = _window(root, base, cut), set()
    for sha, _ in first_parent_line(root, base, cut):
        try:
            named |= set(_window(root, base, sha).named)
        except MarkerConflict:
            continue
    return window, frozenset(named)


def ask(inputs: Mapping[str, object]) -> str:
    """The plan server's answer to its ``release-cards`` read with ``inputs``, run on this host
    by the installed client (:data:`ASK`), which waits at most a minute on each step of its call
    (the tracker's ``client/door.py``, ``ANSWER_SECONDS``).  A read takes no label, so it runs in
    a Claude Code session or not (the tracker's ``client/cli.py``).

    Raises:
        ReleaseError: when the client exits other than 0 (1, the read refused; 2, it failed),
            naming its exit status and what it wrote on standard error.
        OSError: when it cannot be run.
        UnicodeDecodeError: when what it wrote is no UTF-8.
    """
    done = subprocess.run(ASK, input=json.dumps(inputs), capture_output=True, text=True,
                          encoding="utf-8", check=False)
    if done.returncode:
        raise ReleaseError(f"quill release-cards exited {done.returncode}: "
                           f"{done.stderr.strip() or 'it wrote nothing on standard error'}")
    return done.stdout


def _shaped(value: object, members: frozenset[str], what: str) -> dict[str, object]:
    """``value``, a JSON object holding exactly ``members``, named ``what`` for a refusal.

    Raises:
        ReleaseError: when it is no such object.
    """
    if not isinstance(value, dict) or set(value) != members:
        raise ReleaseError(f"{what} in the plan's answer is not the read's: "
                           f"{json.dumps(value)[:200]}")
    return value


def _is_number(value: object) -> bool:
    """Whether ``value`` is a card number as JSON writes one: a whole number, never a JSON
    ``true``, which Python reads as one."""
    return isinstance(value, int) and not isinstance(value, bool)


def _numbers(value: object, what: str) -> tuple[int, ...]:
    """``value``, a JSON list of card numbers, named ``what`` for a refusal.

    Raises:
        ReleaseError: when it is no such list.
    """
    if not isinstance(value, list) or not all(map(_is_number, value)):
        raise ReleaseError(f"{what} in the plan's answer is no list of card numbers: "
                           f"{json.dumps(value)[:200]}")
    return tuple(value)


def _card(value: object) -> dict[str, object]:
    """``value``, one card's entry in the plan's answer: its ``card`` a card number, its
    ``kind`` text or null, and its ``money`` flag and its ``line`` up both null or neither, and
    null for a card of no kind; its line read as a tuple.

    Raises:
        ReleaseError: when it is no such entry.
    """
    entry = _shaped(value, _CARD, "a card")
    kind, money, line = entry["kind"], entry["money"], entry["line"]
    typed = (_is_number(entry["card"]) and isinstance(kind, str | None)
             and isinstance(money, bool | None))
    if not typed or (money is None) != (line is None) or (kind is None and money is not None):
        raise ReleaseError(f"a card in the plan's answer is not the read's: "
                           f"{json.dumps(entry)[:200]}")
    if line is not None:
        entry["line"] = _numbers(line, f"{Named(entry['card'], kind)}'s line")
    return entry


def answered(text: str, named: Collection[int]) -> Cards:
    """What the plan says of the cards ``named``, read from ``text``, its answer to the read of
    them (the tracker's ``server/release_cards.py``): a JSON object holding ``cards``, one entry
    for each named card, its ``kind`` (null for a card the plan does not hold) and, for a step or
    a finding, its ``money`` flag and its ``line`` up (each null for any other card);
    ``groups``, each group's ``card``, ``steps`` and ``leaves``; and ``never_ships``.

    Raises:
        ReleaseError: when ``text`` is not of that document's shape (its members, their
            types, ``money`` and ``line`` null together, both null for a card of no kind), or
            answers for other cards than ``named``: misread, it would judge a release by facts
            the plan never stated.  What an answer of that shape says is the plan's word
            (ruling plan#4347).
    """
    try:
        document = _shaped(json.loads(text), _ANSWER, "the document")
    except json.JSONDecodeError as error:
        raise ReleaseError(f"the plan's answer is no JSON ({error}): {text[:200]!r}") from error
    if not isinstance(document["cards"], list) or not isinstance(document["groups"], list):
        raise ReleaseError("the plan's answer holds its cards or its groups as no list")
    cards = [_card(entry) for entry in document["cards"]]
    if sorted(entry["card"] for entry in cards) != sorted(named):
        raise ReleaseError(f"the plan answered for {_listed(sorted(e['card'] for e in cards))}, "
                           f"and the release names {_listed(sorted(named))}")
    groups = [_shaped(entry, _GROUP, "a group") for entry in document["groups"]]
    if not all(_is_number(group["card"]) for group in groups):
        raise ReleaseError("a group in the plan's answer names no card number")
    return Cards(
        {entry["card"]: entry["money"] for entry in cards if entry["money"] is not None},
        {entry["card"]: entry["line"] for entry in cards if entry["line"] is not None},
        {group["card"]: _numbers(group["steps"], "a group's steps") for group in groups},
        {group["card"]: frozenset(_numbers(group["leaves"], "a group's leaves"))
         for group in groups},
        frozenset(_numbers(document["never_ships"], "never_ships")),
        {entry["card"]: entry["kind"] for entry in cards})


def read(root: Path, base: str, cut: str, ask_plan: Callable[[Mapping[str, object]], str]
         ) -> Cards:
    """What ``cut`` knows of the release ``<base>..<cut>``: the plan's answer, by
    ``ask_plan`` (:func:`ask`, or a test's), to its read of every card the window of any cut on
    the cut's first-parent line names (the cuts the release can offer), with the cards
    production holds after the cut as what shipped.  ``base`` and ``cut`` are resolved shas:
    the windows and the shipped sets are cached by them.

    Raises:
        ReleaseError: when the plan's answer is not of the read's shape (:func:`answered`),
            or ``ask_plan`` refuses (:func:`ask`).
        OSError, UnicodeDecodeError: when the read cannot be run (:func:`ask`).
        tools.quill.door.MarkerConflict: when a marker conflicts in the merge of ``base``
            and ``cut`` (an earlier cut's conflict refuses that cut alone: :func:`carried`).
        tools.ci.gitcmd.GitError: when git cannot read the range.
    """
    window, named = _offered(root, base, cut)
    return answered(ask_plan({"cards": sorted(named), "shipped": sorted(window.after)}), named)


def _listed(numbers: Collection[int]) -> str:
    """``numbers`` as the cards they are, for a refusal of an answer that need not say their
    kinds."""
    if not numbers:
        return "no card"
    return f"{'card' if len(numbers) == 1 else 'cards'} {', '.join(map(str, numbers))}"


def _step(number: int) -> str:
    """The id of card ``number``, a group, a step below one or a card above another: each is a
    step, by what the read answers (the module docstring)."""
    return str(Named(number, STEP))


def key(name: str, known: Cards) -> str:
    """The id of the card ``name`` names on the command line, in any form a card is named by
    (:func:`tools.quill.door.card_named`), where the plan's answer ``known`` holds it, so it is
    the key its :class:`~tools.release._model.Step` has; ``name`` as given where it does not.

    Raises:
        ReleaseError: when it states a kind that is not the card's (ruling#5033): the kind or
            the number was mistyped, and which of the two only its writer knows.
    """
    named = card_named(name)
    if named is None or (kind := known.kinds.get(named.number)) is None:
        return name
    held = Named(named.number, kind)
    if named.kind not in (None, kind):
        raise ReleaseError(f"{named} is no {named.kind}: {held} is a {kind}; check the number, "
                           "then name the card by its own kind")
    return str(held)


def _at(shas: Collection[str]) -> str:
    """Where a card's marker changed in the window, for a refusal naming the marker; empty when
    no commit of it changed the marker."""
    return f" (changed at {', '.join(sha[:12] for sha in shas)})" if shas else ""


def _unreadable(window: _Window, known: Cards) -> list[str]:
    """Each thing this reader cannot read in ``window``, a release's window: a card the plan
    does not hold, or holds as no work; and an entry under the markers' directory that is no
    card's marker."""
    lines: list[str] = []
    for number, shas in sorted(window.named.items()):
        if number in known.money:
            continue
        kind = known.kinds[number]
        what = ("a card the plan does not hold, so whether it moves money cannot be read "
                "(R-BAL289); no command of the plan deletes a card" if kind is None else
                f"{Named(number, kind)}, which no commit ships, so it names no work whose flag "
                "can be read; no command of the plan makes a step or a finding another kind")
        lines.append(f"{MARKERS}/{number}{_at(shas)} names {what}, and the landing check refuses "
                     "such a marker, so it landed under the GitHub tracker")
    return lines + [f"{path} is no card's marker (a marker is the file {MARKERS}/<card "
                    "number>), so what this release changes there cannot be read"
                    for path in window.strays]


def _counts(number: int, known: Cards, held: frozenset[int]) -> bool:
    """Whether a card the window names touches the groups above it, in a release whose
    production ``held`` on one side or the other: one that will never ship (``known``'s
    dropped) touches them only while production holds it, at the base or at the cut judged
    (kept by the release, carried in by it or taken out by it; judged per cut, so an
    offered cut that still ships it is held to its siblings)."""
    return number not in known.dropped or number in held


def _member(step: int, group: int, known: Cards, before: frozenset[int],
            after: frozenset[int]) -> bool:
    """Whether ``step``, a step below ``group``, is a member of it in a release whose
    production holds ``before`` at its base and ``after`` at the cut judged: a leaf of it
    that can still ship, any step production holds at the cut, or a step that will never
    ship that production holds at the base (the coordinator's C', under R-BAL207,
    2026-10-14)."""
    return (step in after or (step in known.dropped and step in before)
            or (step in known.leaves[group] and step not in known.dropped))


def _group(group: int, known: Cards, touching: Mapping[int, tuple[int, ...]],
           before: frozenset[int], after: frozenset[int]) -> Group:
    """One group a release touches: each of its members (:func:`_member`), sorted by
    whether the window names it and whether production holds it ``before`` the release
    (at its base) and ``after`` it (at the judged cut) -- carried in by it, released
    before it, taken out by it (undone), or held on neither side (missing) -- and apart,
    each member that will never ship; and each card the window names that touches the
    group and is no member of it, with the cards between (:func:`_route`; the group's own
    card names itself).  ``touching`` maps each card the window
    names to the groups it touches (:func:`_counts`)."""
    members = tuple(step for step in known.groups[group]
                    if _member(step, group, known, before, after))

    def keys(test: Callable[[int], bool]) -> tuple[str, ...]:
        return tuple(_step(member) for member in members if test(member))
    return Group(_step(group),
                 carried=keys(lambda member: member in touching and member in after),
                 released=keys(lambda member: member not in touching and member in after),
                 missing=keys(lambda member: member not in before and member not in after),
                 undone=keys(lambda member: member in before and member not in after),
                 through=tuple(_route(walk[:walk.index(group) or 1], known.kinds)
                               for number, walk in sorted(known.lines.items())
                               if group in touching.get(number, ())
                               and number not in members),
                 dead=keys(lambda member: member in known.dropped))


def _route(walk: tuple[int, ...], kinds: Mapping[int, str | None]) -> str:
    """A named card's way up to a group, for the report: ``walk``, the card and each card
    above it short of the group, each joined to the next by its link -- a finding (by its
    kind in ``kinds``) to its owner, the step it belongs to (R-BAL395), and each other card
    to the step it is under."""
    first, *rest = walk
    text = str(Named(first, kinds[first]))
    for index, step in enumerate(rest):
        link = "owned by" if not index and kinds[first] == FINDING else "under"
        text += f" {link} {_step(step)}"
    return text


def carried(root: Path, base: str, cut: str, known: Cards) -> Carried:
    """What ``<base>..<cut>`` carries, judged with ``known``, the release's cut's
    :class:`Cards` (``cut`` is that cut or an earlier one on its first-parent line; both
    are resolved shas, as :func:`read` takes them).  A marker conflict in the merge of
    ``base`` and ``cut`` is the one reason it is refused: only an earlier cut meets one
    here, since :func:`read` raises for the release's own.

    Raises:
        tools.ci.gitcmd.GitError: when git cannot read the range.
    """
    try:
        window = _window(root, base, cut)
    except MarkerConflict as conflict:
        return Carried((), (), (
            f"{cut[:12]} and {base[:12]} merge with a conflict on {', '.join(conflict.paths)}, "
            "so what releasing this cut would leave production holding of that card cannot be "
            "read: it is not offered",))
    standing, before = window.after, window.before
    held = standing | before
    # The groups each named card touches, nearest first: none for one that does not count.
    touching = {number: tuple(step for step in known.lines.get(number, ())
                              if step in known.groups) if _counts(number, known, held) else ()
                for number in window.named}
    steps = tuple(
        Step(str(Named(number, known.kinds[number])), shas, known.money[number],
             tuple(_step(group) for group in touching[number]),
             undone=number in before and number not in standing)
        for number, shas in sorted(window.named.items()) if number in known.money)
    groups = tuple(_group(group, known, touching, before, standing)
                   for group in sorted({group for each in touching.values() for group in each}))
    return Carried(steps, groups, tuple(_unreadable(window, known)))
