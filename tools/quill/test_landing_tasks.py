"""CI's landing check over a task's done file (ruling ``balance:R-BAL386``): the one write rule
the ship markers are judged by, over ``plan/tasks/`` too, and the one arm it adds, a card's
pull request refused while a task under it that was not dropped lacks its done file.

A task is a piece of one card, a commit inside its one pull request, done when its file
``plan/tasks/T`` is in the merge of dev and main.  The picked text's three rules: only that
card's branch writes a file for a task under it; the card's pull request is refused while an
open task lacks its file; an entry under ``plan/tasks/`` that is no task's file is refused.
Graded hardest, as the plan asks (``plan-tracker-2026-10-23/r385_r386_s3_plan.md``, T2), on a
release and a resync carrying task files.  Which card a task is under, and whether it was
dropped, are the plan's, so the plan tracker's door judges the first two rules, its own tests
grading each sentence (``shekel-tracker:tests/test_landing.py``): the tests here grade the
done files each history sends it as written and as held (:func:`_histories.sent`), and that
what no claim writes asks it nothing.  Every history is built and judged by the builders the
landing tests share (:mod:`tools.quill._histories`).
"""
from __future__ import annotations

import pytest

from tools.ci.scratch import commit_files, point_dev, point_main, run
from tools.quill._names import marker, task_file
from tools.quill._histories import MON, TUE, answering, built, claim, judging, merge, never, piece
from tools.quill._histories import sent, start, undone, verdict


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


# ------------------------------------------------- the card's claim, and the tasks it owes


def test_a_claim_sends_the_done_file_it_writes_as_its_tasks_and_as_done(check, code):
    """card/7 lands card 7 with the piece finishing task 12, its done file beside it: the door
    is sent task 12 as a done file the change writes, which it judges is under card 7, and as
    one M holds, so card 7 owes it nothing; it lands when the door answers no refusal."""
    root, base = code
    asked = []
    door = answering(asked)
    status, out, _ = check(base, built(root, base, 7, 12), "card/7", door=door)
    assert (status, out) == (0, verdict("card/7", 1, 0, tasks=1) + "\n")
    assert asked == [sent("card/7", {7}, tasks={12}, done={12})]


def test_a_done_file_landed_before_is_sent_as_done_and_not_as_written(check, code):
    """Card 7 landed on dev with task 12's piece; a person then moved task 12 under card 9.
    card/9, cut from that dev, writes no done file for task 12, but M's tree holds the one
    card 7 landed, so task 12 is sent as done, as sync reads it, and never as written: the door
    judges card 9 owing it nothing."""
    root, base = code
    point_dev(root, landed := merge(root, base, built(root, base, 7, 12), "Merge card/7"))
    asked = []
    door = answering(asked)
    status, out, _ = check(landed, claim(root, landed, 9)[1], "card/9", door=door)
    assert (status, out) == (0, verdict("card/9", 1, 0) + "\n")
    assert asked == [sent("card/9", {9}, done={12}, shipped={7, 9})]


@pytest.mark.parametrize("head", ["feat/x", None], ids=["a branch of no card", "a fork's"])
def test_a_done_file_from_no_claim_is_refused_unread(check, code, head):
    """A branch that is no claim writes task 12's done file: only the claim of the card the
    task is under may, so it is refused, the door never asked."""
    root, base = code
    status, out, _ = check(base, piece(root, base, 12), head)
    who = head or "a branch of another repository"
    assert (status, out.splitlines()) == (1, [
        f"REFUSED -- plan/tasks/12: {who} adds it, but a task's done file is written only on "
        "the claim of the card the task is under (quill task-file task#12 writes it there)",
        verdict(who, 0, 1, tasks=1)])


# ------------------------------------------------ rules 1 and 2: what a done file is, a delete


@pytest.mark.parametrize("path", ["plan/tasks/notes", "plan/tasks/012", "plan/tasks/12/inner",
                                  "plan/tasks", "plan/tasks/9223372036854775808"])
def test_an_entry_that_is_no_tasks_done_file_is_refused_and_its_delete_lands(check, code, path):
    """A name that is no task number, a leading zero, a directory below, the directory itself
    a file, and a number past the plan's largest (ruling#4288) are no task's done file:
    refused from any branch; a change deleting one lands, the door never asked."""
    root, base = code
    status, out, _ = check(base, commit_files(root, base, "stray", {path: "x\n"}), "feat/x")
    assert (status, out.splitlines()[0]) == (1, (
        f"REFUSED -- {path}: no task's done file is named so (a done file is the file "
        "plan/tasks/<task number>), so no change may add or change it"))
    point_dev(root, stray := commit_files(root, base, "stray", {path: "x\n"}))
    assert check(stray, commit_files(root, stray, "clean", {path: None}), "clean")[0] == 0


def test_a_delete_of_a_done_file_lands_from_any_branch_unread(check, code):
    """Card 7 landed on dev with task 12's piece.  A branch of no card deletes task 12's done
    file, a person's "not done": a delete, which lands, the door never asked."""
    root, base = code
    landed = merge(root, base, built(root, base, 7, 12), "Merge card/7")
    not_done = commit_files(root, landed, "task 12 is not done", {task_file(12): None})
    assert check(landed, not_done, "feat/x")[:2] == (0, verdict("feat/x", 0, 0, tasks=1) + "\n")


def test_a_gitlink_at_a_tasks_done_file_is_no_done_file(check, code):
    """A submodule's commit (a gitlink) at ``plan/tasks/12``: every reader of the task files
    names it no task's, so rule 1 refuses it."""
    root, base = code
    run(root, "checkout", "--quiet", "--detach", base)
    run(root, "update-index", "--add", "--cacheinfo", f"160000,{base},{task_file(12)}")
    run(root, "commit", "--quiet", "-m", "a gitlink at plan/tasks/12")
    status, out, _ = check(base, run(root, "rev-parse", "HEAD"), "feat/x")
    assert (status, out.splitlines()[0]) == (1, (
        "REFUSED -- plan/tasks/12: a done file is a file, and what this change writes there is "
        "none (a submodule's commit), which no reader counts as task 12's done file, so no "
        "change may add or change it"))


def test_the_records_door_never_opens_for_a_done_file(check, code):
    """A change into main adding card 2's marker and task 3's done file is no records-only
    change (R-BAL363 records cards alone): each is refused as its own claim's to write, the
    door never asked."""
    root, base = code
    records = commit_files(root, base, "records", {marker(2): "landed before records\n",
                                                   task_file(3): f"done {MON}\n"})
    status, out, _ = check(base, records, "records", base="main")
    assert (status, out.splitlines()) == (1, [
        "REFUSED -- plan/ships/2: records adds it, but only card 2's own claim, card/2, may "
        "record it",
        "REFUSED -- plan/tasks/3: records adds it, but a task's done file is written only on "
        "the claim of the card the task is under (quill task-file task#3 writes it there)",
        verdict("records", 1, 2, "main", tasks=1)])


# -------------------------------------- rules 3 and 4: a release, a resync, a revert of a revert


def test_a_release_carries_the_done_files_dev_took_in_unread(check, code):
    """Card 7 lands on dev with task 12's piece, begun as ``quill start`` begins it.  The
    release brings the merge through which dev took the done file in with the marker and
    card 7's file naming its task in progress: carried, judged where they landed, so it lands
    in main, the door never asked."""
    root, base = code
    point_dev(root, dev := merge(root, base, built(root, base, 7, 12), "Merge card/7"))
    assert check(base, dev, "dev", base="main")[:2] == (
        0, verdict("dev", 1, 0, "main", tasks=1) + "\n")


def test_a_resync_carries_a_hotfixs_done_files_unread(check, code):
    """Hotfix card 8 lands on main with task 13's piece, begun as ``quill start`` begins it;
    main, brought back into dev, carries the merge through which main took its done file and
    card 8's file naming its task in progress in: it lands, the door never asked."""
    root, base = code
    point_main(root, hotfix := merge(root, base, built(root, base, 8, 13), "Merge card/8"))
    dev = commit_files(root, base, "dev's own work", {"app.py": "dev\n"})
    assert check(dev, hotfix, "main")[:2] == (0, verdict("main", 1, 0, tasks=1) + "\n")


def test_a_copy_of_a_done_file_dev_took_in_is_refused(check, code):
    """Card 7 lands on dev with task 12's piece.  A change into main copying task 12's done
    file alone holds dev's line without the merge that landed its work: refused from any
    branch, as a marker's copy is."""
    root, base = code
    point_dev(root, merge(root, base, built(root, base, 7, 12), "Merge card/7"))
    copied = commit_files(root, base, "copy", {task_file(12): f"done {MON}\n"})
    status, out, _ = check(base, copied, "copy", base="main")
    assert (status, out.splitlines()[0]) == (1, (
        "REFUSED -- plan/tasks/12: origin/dev took this very line in, but this change does not "
        "bring the commit through which it did, or holds the one through which it undid it, so "
        "it would record task 12 where its code is not, or mark it done again with no change "
        "to its record: the line comes from origin/dev only through the merge that took it in, "
        "and a task undone is done again from a fresh done file (quill task-file task#12), "
        "which writes a new line"))


def test_a_task_undone_is_done_again_only_from_a_fresh_done_file(check, code):
    """Card 7 lands on dev with task 12's piece, and dev reverts it, done file and all.  A
    fresh claim of card 7 bringing back task 12's old line (a revert of its revert) would
    mark it done with no change to its record: refused, the claim's own branch included, and
    never sent to the door as a done file it writes.  A fresh done file, a new line, lands."""
    root, base = code
    landed = merge(root, base, built(root, base, 7, 12), "Merge card/7")
    reverted = undone(root, landed, 7, 12)
    again = claim(root, reverted, 7, TUE)[1]
    asked = []
    door = answering(asked)
    status, out, _ = check(reverted, piece(root, again, 12), "card/7", door=door)
    assert (status, out.splitlines()) == (1, [
        "REFUSED -- plan/tasks/12: origin/dev held this very line once and undid it, so it "
        "would mark task 12 done again with no change to its record: a task undone is done "
        "again from a fresh done file (quill task-file task#12), which writes a new line",
        verdict("card/7", 1, 1, tasks=1)])
    assert check(reverted, piece(root, again, 12, TUE), "card/7", door=door)[:2] == (
        0, verdict("card/7", 1, 0, tasks=1) + "\n")
    assert asked == [sent("card/7", {7}, done={12}),
                     sent("card/7", {7}, tasks={12}, done={12})]


# ------------------------------------------------ rule 8: a done file left as it was, changed


def test_a_resync_keeping_a_done_file_mains_hotfix_deleted_is_refused(check, code):
    """Card 7 lands on dev with task 12's piece and is released; a hotfix on main reverts it,
    done file and all.  A resync built by hand takes the hotfix but keeps task 12's done
    file: it writes nothing there, yet task 12 would read done with its code gone.  Refused,
    in a task's words."""
    root, base = code
    dev = merge(root, base, built(root, base, 7, 12), "Merge card/7")
    point_main(root, main_tip := undone(root, merge(root, base, dev, "release"), 7, 12))
    kept = commit_files(root, dev, "keep the done file",
                        {marker(7): None, "w7.txt": None, "t12.txt": None})
    resync = run(root, "commit-tree", f"{kept}^{{tree}}", "-p", dev, "-p", main_tip, "-m",
                 "resync")
    status, out, _ = check(dev, resync, "resync")
    assert (status, out.splitlines()) == (1, [
        "REFUSED -- plan/tasks/12: task 12 would read done once this change and origin/main "
        "meet, as it does not once origin/dev and origin/main do, though this change writes no "
        "line of it: a merge keeping a done file the other side deleted marks a task done "
        "again with no change to its record; take the delete their merge takes, or write task "
        "12's done file again (quill task-file task#12), which writes a new line",
        verdict("resync", 1, 1)])


def test_a_resync_dropping_a_hotfixs_done_file_is_refused(check, code):
    """Hotfix card 8 lands on main with task 13's piece.  A resync built by hand takes its
    code but drops task 13's done file: task 13 would read not done with its code running.
    Refused, in a task's words; git's own resync lands."""
    root, base = code
    point_main(root, hotfix := merge(root, base, built(root, base, 8, 13), "Merge card/8"))
    dropped = commit_files(root, hotfix, "drop the done file", {task_file(13): None})
    resync = run(root, "commit-tree", f"{dropped}^{{tree}}", "-p", base, "-p", hotfix, "-m",
                 "resync")
    status, out, _ = check(base, resync, "resync")
    assert (status, out.splitlines()) == (1, [
        "REFUSED -- plan/tasks/13: task 13 would read not done once this change and "
        "origin/main meet, where it reads done once origin/dev and origin/main do, though this "
        "change writes no line of it: it drops task 13's done file, which origin/main holds, "
        "with no change to its record, and no commit it brings, merges aside, deletes that "
        "very line; if this change keeps task 13's code, take origin/main's file, merging "
        "origin/main itself if this change has not; if it drops task 13's code too, take "
        "origin/main's file, then revert task 13 in a commit that is no merge (a revert "
        "deletes the done file with its code)", verdict("resync", 1, 1)])
    assert check(base, merge(root, base, hotfix, "resync"), "resync")[0] == 0


def test_a_branch_deleting_a_hotfixs_done_file_in_a_commit_of_its_own_lands(check, code):
    """Hotfix card 8 lands on main with task 13's piece.  A branch that merged main in, then
    deletes task 13's done file in a commit of its own, a person's "not done": the change
    shows the delete (R-BAL391), so it lands, as the same drop made in a merge's resolution
    does not (:func:`test_a_resync_dropping_a_hotfixs_done_file_is_refused`)."""
    root, base = code
    point_main(root, hotfix := merge(root, base, built(root, base, 8, 13), "Merge card/8"))
    merged = merge(root, base, hotfix, "merge main in")
    not_done = commit_files(root, merged, "task 13 is not done", {task_file(13): None})
    assert check(base, not_done, "feat/x")[:2] == (0, verdict("feat/x", 1, 0) + "\n")


def test_a_resync_settling_a_done_file_conflict_on_a_line_main_undid_is_refused(check, code):
    """Two done files of task 12 (lines Y and Z) cross: dev merges Z into Y keeping Y, and
    main merges Y into Z also keeping Y, then main's hotfix deletes Y.  dev's and main's
    merge then conflicts on the file though main undid dev's very line.  A resync built by
    hand keeping Y would mark task 12 done again with no change to its record: refused, in a
    task's words, though the file conflicted BEFORE."""
    root, base = code
    one = commit_files(root, base, "done Y", {task_file(12): f"done {MON}\n"})
    two = commit_files(root, base, "done Z", {task_file(12): f"done {TUE}\n"})
    dev = run(root, "commit-tree", f"{one}^{{tree}}", "-p", one, "-p", two, "-m", "dev keeps Y")
    took = run(root, "commit-tree", f"{one}^{{tree}}", "-p", two, "-p", one, "-m", "main takes Y")
    point_main(root, main_tip := commit_files(root, took, "hotfix", {task_file(12): None}))
    resync = run(root, "commit-tree", f"{dev}^{{tree}}", "-p", dev, "-p", main_tip, "-m",
                 "resync")
    status, out, _ = check(dev, resync, "resync")
    assert (status, out.splitlines()) == (1, [
        "REFUSED -- plan/tasks/12: origin/dev and origin/main conflict on it, and this change "
        "settles it on a line origin/main held once and undid, though it writes no line of it, "
        "so it would mark task 12 done again with no change to its record: a task undone is "
        "done again from a fresh done file (quill task-file task#12), which writes a new line",
        verdict("resync", 0, 1)])


def test_a_conflict_a_change_brings_on_a_done_file_refuses_to_judge(check, code):
    """Hotfix card 8 lands on main with task 14's piece (line W), is undone there, and lands
    again with a fresh done file (line Z).  A branch that merged main's first landing in,
    dropping task 14's done file, would make dev and main conflict on it once it lands,
    where before they merge cleanly: whether task 14 is done would be unknown, so nothing is
    judged (exit 2)."""
    root, base = code
    first = merge(root, base, built(root, base, 8, 14), "Merge card/8")
    reverted = undone(root, first, 8, 14)
    point_main(root, merge(root, reverted, piece(root, claim(root, reverted, 8, TUE)[1], 14,
                                                 TUE), "Merge card/8 again"))
    dropped = commit_files(root, merge(root, base, first, "merge main in"), "drop it",
                           {task_file(14): None})
    status, out, err = check(base, dropped, "feat/x")
    assert (status, out) == (2, "")
    assert ("merge with a conflict on plan/tasks/14, which origin/dev and origin/main merge "
            "without, though this change writes none of them, so whether those tasks are done "
            "would be unknown once it lands") in err
