"""CI's landing check over a finding's marker and the findings a claim's card owes (rulings
plan#1777, "With its fix, enforced", and plan#1784, "One owner, always a leaf").

A finding fixed inside the pull request of the step that owns it (``R-BAL395``: its one
owner) ships in that pull request: the step's branch writes the finding's marker
``plan/ships/F`` (``quill finding-file``), rule 5 lets a claim write it only when the plan says
the claim's card owns it, and rule 7 refuses the step's pull request while it owns a finding
git does not say shipped once the change and the other branch meet, neither marked nor handed
on; and a leaf's pull request while a step above it, split into smaller steps, owns one.  Rule
7 is the plan tracker's door's, whose own tests grade each sentence
(``shekel-tracker:tests/test_landing.py``): the tests here grade the facts of git each history
sends it, which say what it judges (:func:`_histories.sent`), and that what no claim writes
asks it nothing.  Every history is built and judged by the builders the landing tests share
(:mod:`tools.quill._histories`).
"""
from __future__ import annotations

import pytest

from tools.ci.scratch import commit_files, point_dev, point_main, run
from tools.quill._git import marker, shipped
from tools.quill._histories import MON, Door, Lookup, card_node, claim, closed, judging
from tools.quill._histories import key_paths, landed, merge, never, sent, start, tracker
from tools.quill._histories import verdict
from tools.quill._queries import blocking
from tools.quill._recorded import recording
from tools.quill._state import sync_plan
from tools.quill._tracker import card_from
from tools.quill.setup_tracker import APP_LOGIN, PLAN


@pytest.fixture(name="code")
def _code(tmp_path):
    """A repository whose ``origin/dev`` and ``origin/main`` hold one base commit; the
    repository and the base (:func:`_histories.start`)."""
    return start(tmp_path)


@pytest.fixture(name="check")
def _check(capsys, code):
    """Judge pull request #600 of branch ``head`` at ``head_sha`` into ``base``, whose tip is
    ``onto`` (:func:`_histories.judging`), asking ``door`` for rule 7 (none may be asked when
    None): its exit status, output and error."""
    judged = judging(capsys, code[0])

    def _run(onto, head_sha, head, *, base="dev", door=None):
        """Judge pull request #600 of ``head`` into ``base`` (the fixture)."""
        return judged(onto, head_sha, head, base, door or never)

    return _run


def _fixed(root, on, finding):
    """The commit on ``on`` fixing finding ``finding``: its fix, and its marker as ``quill
    finding-file`` writes it, ``fixed <MON>``; its sha."""
    return commit_files(root, on, f"fix plan#{finding}",
                        {f"f{finding}.txt": "fix\n", marker(finding): f"fixed {MON}\n"})


def _foreign(head):
    """Rule 5's refusal of finding 12's marker, which ``head``, no claim, adds."""
    return (f"REFUSED -- plan/ships/12: {head} adds it, but only card 12's own claim, card/12, "
            "may record it")


# ------------------------------------------------------- the stand-in, held to GitHub's answer


def test_a_blocker_and_the_read_of_what_a_card_blocks_are_shaped_as_github_answers_them():
    """The recorded read of what step #220 blocks (``recorded/blocking.json``) and the
    recorded node of finding #221, blocked by it: a node :func:`card_node` builds with a
    blocker and, as #221 was recorded, no label holds exactly #221's key paths, less its
    board items, and the stand-in's answer to the read of what a card blocks holds exactly the
    recorded answer's.  The landing check no longer reads them: they go with the stand-in
    tracker (plan#4292)."""
    exchanges = recording("blocking")["exchanges"]
    node = next(exchange["answer"]["data"]["repository"]["c221"] for exchange in exchanges
                if "c221: issue(number: 221)" in ((exchange["body"] or {}).get("query") or ""))
    read = next(exchange["answer"]["data"] for exchange in exchanges
                if "blocking(first" in ((exchange["body"] or {}).get("query") or ""))
    assert key_paths(card_node(221, "finding", labels=(), blocked_by=(220,))) == {
        path for path in key_paths(node) if not path.startswith("projectItems")}
    github = Lookup(tracker(card_node(220), card_node(221, "finding", blocked_by=(220,))))
    assert key_paths(github.graphql(blocking(PLAN), number=220)) == key_paths(read)


# ------------------------------------------------------------- rule 5: whose claim may write it


def test_a_findings_marker_from_a_claim_is_sent_with_its_card(check, code):
    """card/7 lands card 7 with the commit fixing finding 12 and its marker: whose claim may
    write it is the plan's to say, so the door is asked about both cards in one request, and
    lands it when it answers no refusal."""
    root, base = code
    door = Door()
    status, out, _ = check(base, _fixed(root, claim(root, base, 7)[1], 12), "card/7", door=door)
    assert (status, out) == (0, verdict("card/7", 2, 0) + "\n")
    assert door.asked == [sent("card/7", {7, 12})]


def test_a_claim_recording_no_card_of_its_own_sends_the_finding_alone(check, code):
    """card/7 writes finding 12's marker but not its own: rule 5 refuses the claim recording
    nothing, and the door is sent finding 12 alone, the claim's card not among what it
    records, so it judges nothing the claim's card owes and is sent none of its commits; its
    refusal follows rule 5's."""
    root, base = code
    refused = ("plan/ships/12: card/7 writes it, but only card 12's own claim, card/12, may "
               "record it")
    door = Door(refused)
    status, out, _ = check(base, _fixed(root, base, 12), "card/7", door=door)
    assert status == 1
    assert out.splitlines()[1:] == [f"REFUSED -- {refused}", verdict("card/7", 1, 2)]
    assert door.asked == [sent("card/7", {12})]


@pytest.mark.parametrize("head", ["dependabot/uv/requests-2.33.0", None],
                         ids=["dependabot", "a fork"])
def test_a_pull_request_that_is_no_claims_reads_nothing_and_writes_no_findings_marker(
        check, code, head):
    """A Dependabot pull request and a fork's get no secrets: neither is a claim, so neither
    asks the door.  A change of its code alone lands; one writing a finding's marker is
    refused by rule 5, the door never asked."""
    root, base = code
    bump = commit_files(root, base, "bump",
                        {"uv.lock": '[[package]]\nname = "requests"\nversion = "2.33.0"\n'})
    who = head or "a branch of another repository"
    assert check(base, bump, head)[:2] == (0, verdict(who, 0, 0) + "\n")
    status, out, _ = check(base, _fixed(root, base, 12), head)
    assert (status, out.splitlines()) == (1, [_foreign(who), verdict(who, 1, 1)])


# ----------------------------------------------------------- rule 7: the findings a card owes


def test_a_finding_claimed_as_work_of_its_own_is_not_sent_as_shipped(check, code):
    """Finding 12, owned by step 7, is claimed as work of its own (``card/12``, whose own
    marker records it), not landed: git does not say it shipped, so the door, which judges
    card 7 owing it until card/12 lands or 12 is handed on, is sent card 7 alone as
    shipped."""
    root, base = code
    run(root, "update-ref", "refs/remotes/origin/card/12", claim(root, base, 12)[1])
    door = Door()
    assert check(base, claim(root, base, 7)[1], "card/7", door=door)[0] == 0
    assert door.asked == [sent("card/7", {7})]


def test_a_finding_shipped_from_its_own_branch_is_sent_as_shipped(check, code):
    """Finding 12 landed from its own claim on main (a hotfix dev lacks yet): git says it
    shipped once card/7's change and main meet, so the door is sent it as shipped beside card
    7, and owes it no more."""
    root, base = code
    point_main(root, landed(root, base, 12))
    door = Door()
    assert check(base, claim(root, base, 7)[1], "card/7", door=door)[0] == 0
    assert door.asked == [sent("card/7", {7}, shipped={7, 12})]


# ------------------------------------------------------------------ a revert reopens the finding


def test_a_revert_of_the_steps_merge_reopens_each_finding_it_marked(check, code):
    """Josh's "A revert of the step reopens them": card/7 lands card 7 with finding 12's
    marker, and sync would close both; a revert of its merge deletes both markers, which
    passes from any branch (rule 2), the door never asked, and git then says neither shipped,
    so sync reopens both, each closed by the tool."""
    root, base = code
    tip = _fixed(root, claim(root, base, 7)[1], 12)
    assert check(base, tip, "card/7", door=Door())[0] == 0
    point_dev(root, dev := merge(root, base, tip, "Merge card/7"))
    assert {7, 12} <= shipped(root).cards
    reverted = commit_files(root, dev, "Revert card/7", {
        marker(7): None, marker(12): None, "w7.txt": None, "f12.txt": None})
    assert check(dev, reverted, "revert-7")[:2] == (0, verdict("revert-7", 2, 0) + "\n")
    point_dev(root, merge(root, dev, reverted, "Merge revert-7"))
    assert not {7, 12} & shipped(root).cards
    cards = {node["number"]: card_from({**node, "projectItems": {"totalCount": 0, "nodes": []}},
                                       PLAN, "board", APP_LOGIN)
             for node in tracker(closed(card_node(7), "COMPLETED", APP_LOGIN),
                                 closed(card_node(12, "finding", blocked_by=(7,)), "COMPLETED",
                                        APP_LOGIN)).values()}
    assert sync_plan(cards, shipped(root).cards, {}).reopen == [7, 12]


def test_the_records_door_passes_another_cards_marker_from_a_claim_as_from_any_branch(check,
                                                                                     code):
    """card/7's change into main adds only markers: its card's and step 2's, which no commit
    of dev or main ever marked and no claim was made for.  Step 2 is sent as one the
    records-only door (R-BAL363) passes, as from any branch, so the door never judges it a
    finding card 7 owns; card 7 is not, though this clone tracks no card/7, since the change
    is its claim's (the door refuses as CI's defect a request saying otherwise)."""
    root, base = code
    records = commit_files(root, base, "records", {marker(7): "landed before records\n",
                                                   marker(2): "landed before records\n"})
    door = Door()
    assert check(base, records, "card/7", base="main", door=door)[:2] == (
        0, verdict("card/7", 2, 0, "main") + "\n")
    assert door.asked == [sent("card/7", {2, 7}, door={2})]


def test_the_records_door_sends_each_card_it_passes_as_shipped(check, code):
    """A change into main through the records-only door (R-BAL363) adds the marker of step 2,
    and the same change adding finding 5's marker beside it: each card is sent as one the door
    passes, and as shipped, so the plan tracker's door judges step 2 owing finding 5 in the
    first (every door keeps the rule, plan#1784) and owing it no more in the second."""
    root, base = code
    records = commit_files(root, base, "records", {marker(2): "landed before records\n"})
    both = commit_files(root, base, "both", {marker(2): "landed before records\n",
                                             marker(5): "landed before records\n"})
    door = Door()
    for change, cards in ((records, {2}), (both, {2, 5})):
        assert check(base, change, "records", base="main", door=door)[:2] == (
            0, verdict("records", len(cards), 0, "main") + "\n")
    assert door.asked == [sent("records", {2}, door={2}), sent("records", {2, 5}, door={2, 5})]
