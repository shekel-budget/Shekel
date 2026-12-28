"""CI's landing check (X-cx M2): the one write rule over the ship markers a pull request's merge
writes, and the facts of it sent to the plan tracker's door, which judges rule 7 over each card
a change records; nothing calls GitHub or the door.

Every history is a throwaway repository's, built and judged by the builders this module shares
with rule 8's (:mod:`tools.quill._histories`): its markers written as files and its merges
REAL ones, judged as CI judges one: the merge of the pull request's head into its base's tip
(:func:`_check`).  The door is a stand-in (:func:`_histories.answering`): each test here grades
the facts a history sends it (:func:`_histories.sent`) and how its answer ends, and the
tracker's own tests grade the sentences it answers (``shekel-tracker:tests/test_landing.py``).
The pull request is read through a stand-in for GitHub's answer (:func:`_pull`), and its own
read from GitHub's answer is graded apart (:func:`landing.pull_request`).
"""
from __future__ import annotations

import copy
import inspect

import pytest
import requests

from tools.ci.environment import NotSet
from tools.ci.plan_door import ACCESS_ID, ACCESS_SECRET, CLOUDFLARE, DOOR, LANDING, DoorError
from tools.ci.scratch import commit_files, point_dev, point_main, run
from tools.quill import _ci_door, landing
from tools.quill._git import marker
from tools.quill._github import GitHubError
from tools.quill._histories import MON, PERSON, TUE, answering, judging, sent
from tools.quill._histories import card_node as _card
from tools.quill._histories import claim as _claim
from tools.quill._histories import closed as _closed
from tools.quill._histories import key_paths as _paths
from tools.quill._histories import landed as _landed
from tools.quill._histories import merge as _merge
from tools.quill._histories import never as _never
from tools.quill._histories import pull as _pull
from tools.quill._histories import start as _start
from tools.quill._histories import tracker as _tracker
from tools.quill._histories import undone as _undone
from tools.quill._histories import verdict as _verdict
from tools.quill._recorded import recording
from tools.quill.landing import CannotJudge, PullRequest, main, named, pull_from_environment
from tools.quill.landing import pull_request

#: The landing route's place through Cloudflare and the secret holding its key, as the client's
#: words name them.
URL, KEY = CLOUDFLARE.url(LANDING), LANDING.key


@pytest.fixture(name="code")
def _code(tmp_path):
    """A repository whose ``origin/dev`` and ``origin/main`` hold one base commit, the start
    of every history below (:func:`_histories.start`); the repository and the base."""
    return _start(tmp_path)


@pytest.fixture(name="check")
def _check(capsys, code):
    """The check run over the merge-queue group of pull request #600 in ``code``'s repository
    (:func:`_histories.judging`): called with ``onto``, the tip of ``base``, and branch
    ``head`` at ``head_sha``, it judges GitHub's merge of the two, asking ``door`` for rule 7
    (none may be asked when None), and answers its exit status, its output and its error."""
    judged = judging(capsys, code[0])

    def _run(onto, head_sha, head, *, base="dev", door=None):
        """Judge pull request #600 of ``head`` into ``base`` (the fixture)."""
        return judged(onto, head_sha, head, base, door or _never)

    return _run


def test_the_nodes_are_shaped_as_github_answers_the_reader():
    """Two nodes :func:`_card` builds, between them with a type, a label, a parent, a
    sub-issue and a close, hold exactly the key paths the recorded lookup's nodes hold
    between them, less their board items: the fields the card-only reader asks for
    (``_queries.BARE_CARD_FIELDS``).  No recorded node has a blocker, and :func:`_card`
    builds none here, so a blocker's own shape is held in ``test_landing_findings.py``, whose
    revert's cards quill's ``sync`` reads."""
    recorded = next(exchange["answer"]["data"]["repository"]
                    for exchange in recording("tracker")["exchanges"]
                    if "c99999: issue(number: 99999)" in ((exchange["body"] or {}).get("query")
                                                         or ""))
    want = {path for node in recorded.values() if node for path in _paths(node)
            if not path.startswith("projectItems")}
    built = _tracker(_card(1), _closed(_card(2, parent=1), "COMPLETED", PERSON))
    assert _paths(built[1]) | _paths(built[2]) == want


# ---------------------------------------------------- arm 3: m2_probe/f2.sh's and f4.sh's cases


@pytest.mark.parametrize("head", ["revert-601", "card/212"])
def test_a_revert_of_the_revert_never_re_ships_a_card_from_any_branch(check, code, head):
    """Case 1: card 212 lands on dev, a release takes it to main, dev reverts it, and a revert
    of that revert, carrying more code, comes back.  Its marker's line is main's, so a later
    release would show no marker change while the code moved, and count none of it (the
    report's finding 1).  dev's own line held that line once, so it is refused from any
    branch, the card's own claim included: a card undone ships again from a fresh claim."""
    root, base = code
    landed = _landed(root, base, 212)
    point_main(root, _merge(root, base, landed, "release"))
    reverted = _undone(root, landed, 212)
    again = commit_files(root, reverted, 'Revert "Revert plan#212"',
                         {marker(212): f"claimed {MON}\n", "w212.txt": "work\n",
                          "app.py": "a money fix\n"})
    status, out, _ = check(reverted, again, head)
    assert status == 1
    assert out.splitlines() == [
        "REFUSED -- plan/ships/212: origin/dev held this very line once and undid it, so it "
        "would re-ship card 212 with no change to its record, and a release would count none "
        "of the code it brings back: a card undone ships again from a fresh claim (quill claim "
        "212), which writes a new line",
        _verdict(head, 1, 1)]


def test_a_resync_brings_mains_hotfix_without_asking_the_door(check, code):
    """Case 2: hotfix 700 lands on main; main, brought back into dev, carries the merge
    through which main took its marker in, judged where it landed: it passes, and the door is
    not asked again (R-BAL184)."""
    root, base = code
    hotfix = _landed(root, base, 700)
    point_main(root, hotfix)
    dev = commit_files(root, base, "dev's own work", {"app.py": "dev\n"})
    assert check(dev, hotfix, "main")[:2] == (0, _verdict("main", 1, 0) + "\n")


def test_a_branch_that_merged_main_in_brings_its_hotfix(check, code):
    """Case 3: a branch that merged main in after hotfix 700 lands carries main's marker into
    dev, through the same merge: it passes."""
    root, base = code
    point_main(root, hotfix := _landed(root, base, 700))
    feature = commit_files(root, _merge(root, base, hotfix, "merge main in"), "x", {"x.py": "x\n"})
    assert check(base, feature, "feat/x")[0] == 0


def test_a_release_carries_the_claim_dev_held_at_its_cut_or_at_its_tip(check, code):
    """Cases 4 and 5: card 300 lands on dev (its first claim's line), is reverted, and lands
    again from a fresh claim (a new line).  A release cut before the revert carries the first
    line, and one of dev's tip the second: each holds the merge through which dev took its
    line in, so each passes into main, the door never asked."""
    root, base = code
    cut = _landed(root, base, 300)
    tip = _landed(root, _undone(root, cut, 300), 300, TUE)
    point_dev(root, tip)
    assert check(base, cut, "release/1", base="main")[0] == 0
    assert check(base, tip, "dev", base="main")[0] == 0


def test_a_branch_carrying_another_cards_claim_is_refused(check, code):
    """Case 6: a branch merges card 400's in-flight claim and lands it into dev, which would
    ship card 400 half built (the report's finding 2): only card/400 may record it."""
    root, base = code
    carried = _merge(root, base, _claim(root, base, 400)[1], "carry card/400 in")
    status, out, _ = check(base, carried, "feat/cleanup")
    assert status == 1
    assert out.splitlines()[0] == (
        "REFUSED -- plan/ships/400: feat/cleanup adds it, but only card 400's own claim, "
        "card/400, may record it")


@pytest.mark.parametrize("how", ["a copy of its line", "its claim commit alone"])
def test_devs_line_reaches_main_only_with_the_merge_that_landed_it(check, code, how):
    """Cases 7 and 8 (``m2_probe/f4.sh``): card 500 lands on dev.  A change into main that
    copies its marker's line, or merges its claim commit alone, holds the line dev holds but
    not the merge that landed the card's code with it: main would record card 500 shipped
    with none of its code, and the release that later brought the code would count none of
    it.  Refused as a line dev took in that the change does not bring; the release itself
    (case 9) passes."""
    root, base = code
    claimed, work = _claim(root, base, 500)
    point_dev(root, dev := _merge(root, base, work, "Merge card/500"))
    head = (commit_files(root, base, "copy", {marker(500): f"claimed {MON}\n"})
            if how == "a copy of its line" else _merge(root, base, claimed, "claim alone"))
    status, out, _ = check(base, head, "copy", base="main")
    assert status == 1
    assert out.splitlines()[0] == _not_brought(500, "origin/dev")
    assert check(base, dev, "dev", base="main")[0] == 0


def _not_brought(number, other):
    """The refusal of card ``number``'s line, which the branch ``other`` took in, written by a
    change that does not bring it from there."""
    return (f"REFUSED -- plan/ships/{number}: {other} took this very line in, but this change "
            "does not bring the commit through which it did, or holds the one through which it "
            f"undid it, so it would record card {number} where its code is not, or re-ship it "
            f"with no change to its record: the line comes from {other} only through the merge "
            "that took it in, and a card undone ships again from a fresh claim (quill claim "
            f"{number}), which writes a new line")


@pytest.mark.parametrize("into", ["main", "dev"])
def test_a_copy_after_a_landing_and_its_revert_arrived_together_is_refused(check, code, into):
    """M2's review HIGH-1: a card lands on one branch and is reverted there, and a release
    (or resync) takes both to the other, whose history then holds the landing with no marker
    and no code.  A copy of the line into it does not BRING the landing (its first parent
    already holds it): refused, from any branch, card/500 included, as the card would read
    shipped with its code reverted everywhere."""
    root, base = code
    undone = _undone(root, _landed(root, base, 500), 500)
    (point_dev if into == "main" else point_main)(root, undone)
    onto = _merge(root, base, undone, "release" if into == "main" else "resync")
    other = "origin/dev" if into == "main" else "origin/main"
    for head in ("copy", "card/500"):
        copied = commit_files(root, onto, "copy", {marker(500): f"claimed {MON}\n"})
        status, out, _ = check(onto, copied, head, base=into)
        assert status == 1 and out.splitlines()[0] == _not_brought(500, other)


def test_a_line_whose_landing_the_target_holds_already_is_not_brought_again(check, code):
    """Card 5 lands on dev with one line while main holds another (its own hotfix), and the
    release's merge resolves the conflict to main's: main then holds dev's landing without
    its line, and nothing undid it.  A copy of dev's line into main does not BRING that
    landing (main's tip holds it), so it is refused: what was settled is not reopened by a
    copy."""
    root, base = code
    point_dev(root, landed := _landed(root, base, 5))
    hotfix = _landed(root, base, 5, TUE)
    kept = run(root, "commit-tree", f"{hotfix}^{{tree}}", "-p", hotfix, "-p", landed, "-m",
               "release, keeping main's line")
    copied = commit_files(root, kept, "copy", {marker(5): f"claimed {MON}\n"})
    status, out, _ = check(kept, copied, "copy", base="main")
    assert status == 1 and out.splitlines()[0] == _not_brought(5, "origin/dev")


def test_a_revert_of_a_revert_made_on_the_other_branch_is_refused(check, code):
    """M2's review MEDIUM-3: hotfix 700 lands on main and main reverts it; a branch off main
    reverts that revert, with a money fix, into dev.  It brings main's landing AND main's
    undo of it, so it would re-ship 700 with no change to its record, and rule 3 would then
    refuse every release: refused here, from any branch."""
    root, base = code
    reverted = _undone(root, _landed(root, base, 700), 700)
    point_main(root, reverted)
    for head in ("revert-700", "card/700"):
        again = commit_files(root, reverted, 'Revert "Revert plan#700"',
                             {marker(700): f"claimed {MON}\n", "w700.txt": "work\n",
                              "app.py": "a money fix\n"})
        status, out, _ = check(base, again, head)
        assert status == 1 and out.splitlines()[0] == _not_brought(700, "origin/main")


def test_a_queue_groups_later_entry_is_judged_on_the_merge_the_earlier_one_makes(capsys,
                                                                                   code):
    """M2's review: a group of several pull requests into dev, whose tip has not moved yet.
    A later entry's merge stands on the earlier one's, and is judged on it: card/8 after
    card/7's entry records card 8 alone, card 7's marker in what ships beside it; and after
    entries landing card 9 and reverting it, card/9 writing its old line again is refused as
    dev's own line's (rule 3, read at M's first parent, never at dev's tip), the door never
    asked."""
    root, base = code
    asked = []
    door = answering(asked)
    first = _merge(root, base, _claim(root, base, 7)[1], "Merge pull request #601")
    tip = _claim(root, base, 8)[1]
    later = _merge(root, first, tip, "Merge pull request #602")
    queue = f"refs/heads/gh-readonly-queue/dev/pr-602-{first}"
    assert main(["merge_group", later, queue], door, _pull("card/8", tip), root) == 0
    assert asked == [sent("card/8", {8}, shipped={7, 8})]
    capsys.readouterr()
    undone = _undone(root, _landed(root, base, 9), 9)
    again = commit_files(root, undone, "claim 9 by hand", {marker(9): f"claimed {MON}\n"})
    status = main(["merge_group", _merge(root, undone, again), queue], _never,
                  _pull("card/9", again), root)
    assert status == 1
    assert "plan/ships/9: origin/dev held this very line once and undid it" in (
        capsys.readouterr().out)


# ----------------------------------------------------------------- arms 1, 2 and 5: the claim


def test_a_card_branch_asks_the_door_about_its_card(check, code):
    """card/7 adds its marker beside its work: the door is asked about card 7 alone, once, and
    answers no refusal, so it lands."""
    root, base = code
    asked = []
    door = answering(asked)
    status, out, _ = check(base, _claim(root, base, 7)[1], "card/7", door=door)
    assert (status, out) == (0, _verdict("card/7", 1, 0) + "\n")
    assert asked == [sent("card/7", {7})]


def test_a_card_branch_may_undo_another_card_and_the_door_judges_the_other_it_records(check,
                                                                                      code):
    """card/7 also deletes card 5's marker (an undo passes from any branch, unasked) and adds
    card 8's fresh one, which only the plan can say card/7 may write, as a finding card 7 owns
    (ruling#1777): the door is asked about both cards in the one request, and its refusal
    is printed as the check's own, exit 1."""
    root, base = code
    point_dev(root, dev := _landed(root, base, 5))
    tip = commit_files(root, _claim(root, dev, 7)[1], "more",
                       {marker(5): None, marker(8): f"claimed {TUE}\n"})
    refused = ("plan/ships/8: card/7 writes it, but only card 8's own claim, card/8, may record "
               "it")
    asked = []
    door = answering(asked, refused)
    status, out, _ = check(dev, tip, "card/7", door=door)
    assert status == 1
    assert out.splitlines() == [f"REFUSED -- {refused}", _verdict("card/7", 3, 1)]
    assert asked == [sent("card/7", {7, 8})]


def test_a_delete_passes_from_any_branch_and_reads_nothing(check, code):
    """A revert of card 5's landing, from a branch of no card: an undo, which lands."""
    root, base = code
    landed = _landed(root, base, 5)
    assert check(landed, _undone(root, landed, 5), "revert-5")[0] == 0


def test_a_card_branch_pushed_again_after_its_merge_records_nothing(check, code):
    """The report's 5c: card/7 landed, then more work was pushed to it and opened again.  Its
    change holds no marker (dev holds card 7's already), so it records nothing a change from
    card/7 must: refused, the door never asked."""
    root, base = code
    tip = _claim(root, base, 7)[1]
    landed = _merge(root, base, tip, "Merge card/7")
    status, out, _ = check(landed,
                           commit_files(root, tip, "later work", {"app.py": "later\n"}), "card/7")
    assert status == 1
    assert out.splitlines() == [
        "REFUSED -- card/7 adds or changes no plan/ships/7, so it records nothing, though a "
        "change from card/7 records card 7 (pushed again after its merge? later work is a card "
        "of its own)", _verdict("card/7", 0, 1)]


def test_a_branch_of_another_repository_is_no_claim(check, code):
    """A fork's branch named card/7 adds card 7's marker: no claim, so it is refused."""
    root, base = code
    status, out, _ = check(base, _claim(root, base, 7)[1], None)
    assert status == 1
    assert out.splitlines() == [
        "REFUSED -- plan/ships/7: a branch of another repository adds it, but only card 7's "
        "own claim, card/7, may record it",
        _verdict("a branch of another repository", 1, 1)]


@pytest.mark.parametrize("path", ["plan/ships/notes", "plan/ships/07", "plan/ships/7/inner",
                                  "plan/ships", "plan/ships/9223372036854775808"])
def test_an_entry_that_is_no_cards_marker_is_refused_and_its_delete_lands(check, code, path):
    """A name that is no card number, a leading zero, a directory below, the directory itself
    a file, and a number past the plan's largest (ruling#4288) are no card's marker: no
    change may add one, card/7 included (which then records nothing either); a change deleting
    one lands."""
    root, base = code
    status, out, _ = check(base,
                           commit_files(root, base, "stray", {path: "x\n"}), "card/7")
    assert status == 1
    assert out.splitlines()[1] == (
        f"REFUSED -- {path}: no card's marker is named so (a marker is the file plan/ships/<card "
        "number>), so no change may add or change it")
    point_dev(root, stray := commit_files(root, base, "stray", {path: "x\n"}))
    assert check(stray, commit_files(root, stray, "clean", {path: None}),
                 "clean")[0] == 0


# ------------------------------------------------------------------- arm 6: the records door


def test_the_records_door_adds_markers_into_main_for_cards_never_marked(check, code):
    """R-BAL363: a change into main that only adds markers, from any branch, records cards
    whose work landed before records existed, each sent to the door as one it passes, which
    the door judges as it judges any card a change records."""
    root, base = code
    records = commit_files(root, base, "records", {marker(2): "landed before records\n",
                                                   marker(4): "landed before records\n"})
    asked = []
    door = answering(asked)
    status, out, _ = check(base, records, "records", base="main", door=door)
    assert (status, out) == (0, _verdict("records", 2, 0, "main") + "\n")
    assert asked == [sent("records", {2, 4}, door={2, 4})]


@pytest.mark.parametrize("ref", ["refs/remotes/origin/card/900",
                                 "refs/remotes/origin/released/900/20261019T130000Z"])
def test_the_records_door_never_records_a_card_a_claim_was_made_for(check, code, ref):
    """M2's review HIGH-2: card 900 is claimed (live, or released), its work not landed.  A
    change into main adding its claim's line, or a line of its own, would record it with none
    of its code, so the release that later brought the code would count none of it: refused,
    since a claimed card's work is the records' own, not work landed before them."""
    root, base = code
    claimed, work = _claim(root, base, 900)
    run(root, "update-ref", ref, work)
    for head in (_merge(root, base, claimed, "claim alone"),
                 commit_files(root, base, "records", {marker(900): "landed before records\n"})):
        status, out, _ = check(base, head, "records", base="main")
        assert status == 1
        assert out.splitlines()[0] == (
            "REFUSED -- plan/ships/900: a change that only adds markers records work landed "
            "before records existed, but a claim was made for card 900, so only card/900 may "
            "record it")


@pytest.mark.parametrize(("base", "files"), [
    ("dev", {}), ("main", {"app.py": "code\n"})], ids=["into dev", "beside code"])
def test_the_records_door_opens_only_into_main_for_a_change_of_markers_alone(check, code,
                                                                             base, files):
    """Into dev, or beside any other path, a change adding a marker is no records-only change:
    refused, as from any branch that is not the card's."""
    root, start = code
    records = commit_files(root, start, "records", {marker(2): "landed\n", **files})
    status, out, _ = check(start, records, "records", base=base)
    assert status == 1
    assert out.splitlines()[0].startswith("REFUSED -- plan/ships/2: records adds it, but only "
                                          "card 2's own claim, card/2, may record it")


# ---------------------------------------------- arm 7: what the door is sent, and when it is not


@pytest.mark.parametrize(("where", "shipped"), [
    ("nowhere", False), ("on main", True), ("on dev", True), ("on an unlanded branch", False),
    ("on dev, undone by the change", False)])
def test_what_shipped_is_sent_as_the_change_and_the_other_branch_meet(check, code, where,
                                                                     shipped):
    """What the door reads as shipped, which decides whether a finding is owed, is every
    marker git says shipped once the merge and the other branch meet,
    as sync reads it once they have: card 6 shipped on main (a hotfix dev lacks yet) or on dev
    is sent with card/5's own card; card 6 nowhere, only on a branch nothing says lands, or on
    dev but undone by card/5's own change, is not."""
    root, base = code
    onto = base
    if where == "on main":
        point_main(root, _landed(root, base, 6))
    elif where.startswith("on dev"):
        onto = _landed(root, base, 6)
    elif where == "on an unlanded branch":
        run(root, "update-ref", "refs/remotes/origin/feat-x", _claim(root, base, 6)[1])
    tip = _claim(root, onto, 5)[1]
    if where.endswith("undone by the change"):
        tip = commit_files(root, tip, "undo 6", {marker(6): None})
    asked = []
    door = answering(asked)
    assert check(onto, tip, "card/5", door=door)[0] == 0
    assert asked == [sent("card/5", {5}, shipped={5, 6} if shipped else {5})]


def test_a_marker_carried_from_the_other_branch_is_never_asked_about_again(check, code):
    """R-BAL184: card 5 landed on dev as a plain step, and has since been split into smaller
    steps, a container now.  The release carrying it to main never asks the door about it
    again, so permanent history cannot refuse a release for good."""
    root, base = code
    point_dev(root, dev := _landed(root, base, 5))
    assert check(base, dev, "dev", base="main")[0] == 0


def test_the_doors_refusals_follow_gits_each_in_the_doors_order(check, code):
    """card/7 records its card beside an entry that is no card's marker: rule 1's refusal comes
    first, then each of the door's, in the order the door answers them, unsorted, each a
    refusal of the check's own."""
    root, base = code
    tip = commit_files(root, _claim(root, base, 7)[1], "stray", {"plan/ships/notes": "x\n"})
    asked = []
    door = answering(asked, "plan/tasks/12: the door's first", "plan/ships/7: the door's second")
    status, out, _ = check(base, tip, "card/7", door=door)
    assert status == 1
    assert out.splitlines() == [
        "REFUSED -- plan/ships/notes: no card's marker is named so (a marker is the file "
        "plan/ships/<card number>), so no change may add or change it",
        "REFUSED -- plan/tasks/12: the door's first", "REFUSED -- plan/ships/7: the door's second",
        _verdict("card/7", 2, 3)]
    assert asked == [sent("card/7", {7})]


# ------------------------------------------------------------- what cannot be read refuses


def test_a_change_writing_no_marker_lands_without_asking_the_door(check, code):
    """No marker, no question, and no secret needed."""
    root, base = code
    head = commit_files(root, base, "plain", {"app.py": "x\n"})
    assert check(base, head, "feat/x")[:2] == (0, _verdict("feat/x", 0, 0) + "\n")


#: nginx's own page for a 502 as the client quotes it, over several lines.
_NGINX_502 = ("<html>\r\n<head><title>502 Bad Gateway</title></head>\r\n<body>\r\n"
              "<center><h1>502 Bad Gateway</h1></center>\r\n</body>\r\n</html>\r\n")


@pytest.mark.parametrize("fails", [
    DoorError(f"POST {URL} -> 401: {{\"error\": \"the ci door answers CI alone\"}}"),
    DoorError(f"POST {URL} -> 503 after asking 5 times, waiting 60 s in all: {{\"error\": "
              "\"the plan cannot be judged over now\"}"),
    DoorError(f"POST {URL} -> no answer: the door cannot be reached"),
    NotSet(f"{KEY} is not set, so the plan tracker's ci door cannot be asked"),
], ids=["a wrong key", "down for now", "unreachable", "a secret not set"])
def test_a_door_that_judged_nothing_refuses_to_judge(check, code, fails):
    """The door's own error, an answer still down for now after asking again, none at all, or
    a secret the request lacks: rules 1-6, 8 and 9 aside, the change is not judged (exit 2),
    printed on standard error (the client's own words are graded in ``test__ci_door.py``)."""
    root, base = code
    asked = []
    door = answering(asked, fails=fails)
    status, out, err = check(base, _claim(root, base, 7)[1], "card/7", door=door)
    assert (status, out) == (2, "")
    assert err == ("landing check: the plan tracker's ci door judged nothing, so nothing was "
                   f"checked: {fails}\n")
    assert asked == [sent("card/7", {7})]


def test_a_door_answer_over_several_lines_is_one_line(check, code):
    """step#1809: nginx's page, which the client quotes, is held on one line."""
    root, base = code
    fails = DoorError(f"POST {URL} -> 502 after asking 5 times, waiting 60 s in all: "
                      f"{_NGINX_502}")
    status, out, err = check(base, _claim(root, base, 7)[1], "card/7",
                             door=answering([], fails=fails))
    assert (status, out) == (2, "")
    assert err == (
        "landing check: the plan tracker's ci door judged nothing, so nothing was checked: POST "
        f"{URL} -> 502 after asking 5 times, waiting 60 s in all: <html> <head><title>502 Bad "
        "Gateway</title></head> <body> <center><h1>502 Bad Gateway</h1></center> </body> "
        "</html>\n")


@pytest.mark.parametrize("missing", [ACCESS_ID, ACCESS_SECRET, KEY])
def test_without_the_doors_secrets_a_change_recording_a_card_is_not_judged(capsys, code,
                                                                           monkeypatch, missing):
    """CI's default door is the client's (:func:`_ci_door.refusals`), which reads each secret
    as it is about to send, so nothing is sent: with any one unset or empty, a change
    recording a card exits 2 saying which, and one recording none is judged without them."""
    root, base = code
    monkeypatch.delenv(DOOR, raising=False)
    for name in (ACCESS_ID, ACCESS_SECRET, KEY):
        monkeypatch.setenv(name, f"the-{name}")
    tip = _claim(root, base, 7)[1]
    merge = _merge(root, base, tip)
    for value in (None, ""):
        if value is None:
            monkeypatch.delenv(missing)
        else:
            monkeypatch.setenv(missing, value)
        assert main(["pull_request", merge, "600"], pulls=_pull("card/7", tip), root=root) == 2
        assert capsys.readouterr().err == (
            "landing check: the plan tracker's ci door judged nothing, so nothing was checked: "
            f"{missing} is not set, so the plan tracker's ci door cannot be asked\n")
    plain = commit_files(root, base, "plain", {"app.py": "x\n"})
    assert main(["pull_request", _merge(root, base, plain), "600"], pulls=_pull("feat", plain),
                root=root) == 0
    assert inspect.signature(main).parameters["ask"].default is _ci_door.refusals


def test_a_marker_conflicting_with_the_other_branch_refuses_to_judge(check, code):
    """card/7 records a line for card 7 while main holds another: whether it shipped, and
    so what the door would read as shipped, cannot be read until the two are settled, so the
    door is never asked."""
    root, base = code
    point_main(root, commit_files(root, base, "main's", {marker(7): f"claimed {TUE}\n"}))
    status, out, err = check(base, _claim(root, base, 7)[1], "card/7")
    assert (status, out) == (2, "")
    assert "merge with a conflict on plan/ships/7" in err


def test_a_merge_that_is_not_the_pull_requests_refuses_to_judge(capsys, code):
    """A commit of one parent, a merge whose second parent is another branch's than the head
    GitHub names, and a commit this repository lacks: exit 2, nothing judged."""
    root, base = code
    tip = _claim(root, base, 7)[1]
    elsewhere = _merge(root, base, _claim(root, base, 8)[1])
    for merge, said in ((tip, "is not a merge of pull request #600's head"),
                        (elsewhere, "is not a merge of pull request #600's head"),
                        ("f" * 40, "git rev-list")):
        assert main(["pull_request", merge, "600"], _never, _pull("card/7", tip), root) == 2
        err = capsys.readouterr().err
        assert err.startswith(f"landing check: {merge[:12]} could not be judged, so nothing "
                              "was checked: ") and said in err


def test_a_push_and_a_pull_request_into_another_branch_judge_nothing(capsys, code):
    """A push to main was judged in main's queue; a pull request into a branch stacked on
    another lands nothing on dev or main yet: each exits 0, saying so."""
    root, base = code
    assert main(["push", base, ""], _never, _pull("x", base), root) == 0
    assert "judged in main's merge queue" in capsys.readouterr().out
    assert main(["pull_request", base, "7"], _never, _pull("x", base, "feat/a"), root) == 0
    assert capsys.readouterr().out == (
        "landing check: pull request #7 merges into feat/a, neither dev nor main: what it "
        "carries is judged when feat/a's own pull request lands it\n")


@pytest.mark.parametrize("fails", [
    GitHubError(404, "GET /repos/o/r/pulls/7 -> 404"), requests.ConnectionError("unreachable"),
    CannotJudge("the forge's answer for pull request #7 lacks 'base'")])
def test_a_pull_request_that_cannot_be_read_refuses_to_judge(capsys, fails):
    """GitHub's error, no answer, or an answer lacking a field: exit 2, nothing judged."""
    def _fails(number):
        raise fails
    assert main(["pull_request", "a" * 40, "7"], _never, _fails) == 2
    assert capsys.readouterr().err == (
        f"landing check: pull request #7 could not be read, so nothing was checked: {fails}\n")


def test_a_pull_request_read_cut_off_is_one_line(capsys):
    """step#1809: the pull request's read prints its failure as one line too."""
    def _fails(number):
        raise GitHubError(504, f"GET https://api.github.com/repos/o/r/pulls/{number} -> 504 "
                               "after 3 re-sends: <html>\n</html>")
    assert main(["pull_request", "a" * 40, "7"], _never, _fails) == 2
    assert capsys.readouterr().err == (
        "landing check: pull request #7 could not be read, so nothing was checked: GET "
        "https://api.github.com/repos/o/r/pulls/7 -> 504 after 3 re-sends: <html> </html>\n")


@pytest.mark.parametrize("missing", ["GITHUB_TOKEN", "GITHUB_REPOSITORY", "GITHUB_API_URL"])
def test_the_pull_request_is_read_with_the_jobs_token_from_its_repository(monkeypatch, missing):
    """The job's own token reads the run's repository's pull request, from the API the runner
    names, whichever forge's it is (finding#4985); any of the three unset, nothing is read."""
    asked = []

    class _GitHub:
        """A forge answering one pull request's read."""

        @classmethod
        def at(cls, api, token):
            """Keep the address and the token."""
            asked.append((api, token))
            return cls

        @staticmethod
        def rest(method, path):
            """Answer the read."""
            asked.append((method, path))
            return {"base": {"ref": "dev"},
                    "head": {"ref": "card/7", "sha": "a" * 40, "repo": {"full_name": "o/r"}}}

    monkeypatch.setattr(landing, "GitHub", _GitHub)
    monkeypatch.setenv("GITHUB_TOKEN", "the-jobs-token")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_API_URL", "http://forge.invalid:3000/api/v1")
    assert pull_from_environment(7) == PullRequest(7, "dev", "card/7", "a" * 40)
    assert asked == [("http://forge.invalid:3000/api/v1", "the-jobs-token"),
                     ("GET", "/repos/o/r/pulls/7")]
    monkeypatch.delenv(missing)
    with pytest.raises(landing.NotSet, match=f"{missing} is not set"):
        pull_from_environment(7)


_ANSWER = {"base": {"ref": "dev"},
           "head": {"ref": "card/7", "sha": "a" * 40, "repo": {"full_name": "o/r"}}}


@pytest.mark.parametrize(("change", "head"), [
    (lambda answer: None, "card/7"),
    (lambda answer: answer["head"].update(repo=None), None),
    (lambda answer: answer["head"].update(repo={"full_name": "fork/r"}), None),
], ids=["this repository's", "a deleted repository's", "a fork's"])
def test_a_head_is_a_claim_only_as_a_branch_of_this_repository(change, head):
    """GitHub's answer read: the head branch is named only when it is this repository's."""
    answer = copy.deepcopy(_ANSWER)
    change(answer)
    assert pull_request(7, answer, "o/r") == PullRequest(7, "dev", head, "a" * 40)


@pytest.mark.parametrize("change", [
    lambda answer: answer.pop("base"), lambda answer: answer["head"].pop("sha"),
    lambda answer: answer["head"]["repo"].pop("full_name"),
    lambda answer: answer["base"].update(ref=None), lambda answer: answer.update(head=None),
], ids=["no base", "no head sha", "no head repository name", "a base that is no text",
        "a null head"])
def test_an_answer_lacking_what_the_rule_reads_cannot_be_judged(change):
    """A field missing, null where an object belongs, or no text where a name belongs: never
    read as a pull request into no branch, which would judge nothing and pass."""
    answer = copy.deepcopy(_ANSWER)
    change(answer)
    with pytest.raises(CannotJudge, match="pull request #7"):
        pull_request(7, answer, "o/r")


@pytest.mark.parametrize(("args", "number"), [
    (["pull_request", "a" * 40, "7"], 7),
    (["merge_group", "a" * 40, f"refs/heads/gh-readonly-queue/dev/pr-594-{'b' * 40}"], 594),
    (["merge_group", "a" * 64, f"gh-readonly-queue/main/pr-12-{'b' * 64}"], 12),
    (["pull_request", "a" * 40, "07"], None), (["pull_request", "a" * 40, ""], None),
    (["merge_group", "a" * 40, "7"], None),
    (["merge_group", "a" * 40, f"gh-readonly-queue/dev/pr-594-{'b' * 12}"], None),
    (["pull_request", "a" * 40, f"gh-readonly-queue/dev/pr-594-{'b' * 40}"], None),
    (["workflow_dispatch", "a" * 40, "7"], None), (["pull_request", "a" * 12, "7"], None),
    (["pull_request", "a" * 40], None), ([], None)])
def test_a_command_line_names_its_pull_request_by_its_event(args, number):
    """A pull request's own number; the number a queue group's branch ends with; each beside
    a full commit id.  Anything else names none."""
    assert named(args) == number


def test_a_command_line_naming_no_pull_request_is_refused(capsys):
    """Exit 2, with the usage."""
    assert main(["pull_request", "dev", "7"], _never) == 2
    assert capsys.readouterr().err.startswith("usage: python -m tools.quill.landing ")
