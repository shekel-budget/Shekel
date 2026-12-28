"""CI's backstop to the commit hook (ruling#1872; step#1861's spec, item 5,
``tools/quill/_stamps.py``): a card's pull request is refused while a commit of its claim names
no task under the card.

Which card a task is under is the plan's, so the plan tracker's door judges each commit, its own
tests grading each sentence (``shekel-tracker:tests/test_landing.py``); which of the claim's
commits are held to naming one is git's (:func:`_stamps.work`), so the tests here grade the
commits each history sends the door, each with the tasks its trailers name (:func:`_sent`), and
that a change recording no card of its claim's, or from no claim, sends none.  Each history
starts from a base whose tree holds the hook's code (:func:`_hooked`), as ``dev`` does once the
hook lands, unless the test is of a branch claimed before that.  Every history is built and
judged by the builders the landing tests share (:mod:`tools.quill._histories`): card 7, task 12
under it.
"""
from __future__ import annotations

import pytest
import yaml

from tools.ci.repo_root import REPO
from tools.ci.scratch import commit_files, run
from tools.quill import _stamps, commit_hook
from tools.quill._names import marker, task_file
from tools.quill._histories import MON, TUE, answering, begun, judging, merge, never, sent, start
from tools.quill._histories import verdict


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


def _hooked(root, on):
    """``on`` with the commit hook's code landed (:data:`_stamps.HOOK`); its sha."""
    return commit_files(root, on, "the commit hook lands", {_stamps.HOOK: "the hook\n"})


def _claimed(root, on):
    """Card 7's claim on ``on``, as ``quill claim`` makes it: a commit adding its marker and
    nothing else; its sha."""
    return commit_files(root, on, "claim plan#7", {marker(7): f"claimed {MON}\n"})


def _begun(root, on):
    """Task 12 begun on ``on``, as ``quill start`` begins it on ``card/7``
    (:func:`_histories.begun`); its sha."""
    return begun(root, on, 7, 12)


def _ended(root, on):
    """The commit ending task 12's piece on ``on``: its last work and its done file, named
    by the hook's stamp; its sha."""
    return commit_files(root, on, "the piece's end\n\nTask: plan#12",
                        {"end.py": "end\n", task_file(12): f"done {MON}\n"})


#: How a commit beginning task 12 (:func:`_begun`) and one ending it (:func:`_ended`) are sent.
_BEGUN, _ENDED = ("start plan#12: a piece", (12,)), ("the piece's end", (12,))


def _judged(check, onto, tip, base="dev"):
    """Judge card/7's pull request of ``tip`` into ``base`` at ``onto`` (the fixture ``check``),
    which lands with the door answering no refusal, as card 7's claim ending task 12; the
    commits the door was sent, each its sha, subject and the tasks it names, oldest first."""
    asked = []
    door = answering(asked)
    assert check(onto, tip, "card/7", base=base, door=door)[:2] == (
        0, verdict("card/7", 1, 0, base=base, tasks=1) + "\n")
    assert len(asked) == 1
    commits = asked[0].commits
    assert asked == [sent("card/7", {7}, tasks={12}, done={12}, commits=commits)]
    return [(stamp.sha, stamp.subject, stamp.tasks) for stamp in commits]


def test_a_claims_every_commit_is_sent_oldest_first_but_its_claim_commit(check, code):
    """card/7's claim commit, then task 12's piece in three commits -- its start, its work,
    and its end with its done file in the last -- each naming task 12: each but the claim
    commit is sent, oldest first, in the one request about card 7 and task 12."""
    root, base = code
    onto = _hooked(root, base)
    started = _begun(root, _claimed(root, onto))
    work = commit_files(root, started, "half the piece\n\nTask: plan#12", {"half.py": "half\n"})
    ended = _ended(root, work)
    assert _judged(check, onto, ended) == [(started, *_BEGUN), (work, "half the piece", (12,)),
                                          (ended, *_ENDED)]


@pytest.mark.parametrize("base", ["dev", "main"])
def test_a_commit_of_the_claim_naming_no_task_is_sent_naming_none(check, code, base):
    """A commit of card/7 made with the hook skipped names no task: it is sent so, into dev or
    main, for the door to refuse."""
    root, start_ = code
    onto = _hooked(root, start_)
    started = _begun(root, _claimed(root, onto))
    loose = commit_files(root, started, "made with the hook skipped", {"loose.py": "loose\n"})
    ended = _ended(root, loose)
    assert _judged(check, onto, ended, base) == [
        (started, *_BEGUN), (loose, "made with the hook skipped", ()), (ended, *_ENDED)]


def test_a_commit_is_sent_with_each_card_its_trailers_name_in_their_order(check, code):
    """A commit of card/7 naming task 12, then task 21, twice over, made with the hook skipped
    (the hook refuses a message naming two tasks): it is sent naming each, in its trailers'
    order, twice where they name one twice, for the door to judge which is a task under card
    7."""
    root, base = code
    onto = _hooked(root, base)
    started = _begun(root, _claimed(root, onto))
    both = commit_files(root, started,
                        "two pieces at once\n\nTask: plan#21\nTask: plan#12\nTask: plan#21",
                        {"both.py": "both\n"})
    ended = _ended(root, both)
    assert _judged(check, onto, ended) == [
        (started, *_BEGUN), (both, "two pieces at once", (21, 12, 21)), (ended, *_ENDED)]


def test_the_claim_commit_and_a_merge_of_dev_are_never_sent(check, code):
    """card/7 merges dev in, which moved on with a commit of its own; neither the merge nor
    the claim commit names a task, and neither is work: neither is sent, nor dev's commit."""
    root, base = code
    onto = _hooked(root, base)
    moved = commit_files(root, onto, "dev's own work", {"dev.py": "dev\n"})
    started = _begun(root, _claimed(root, onto))
    ended = _ended(root, merge(root, started, moved, "Merge origin/dev into card/7"))
    assert _judged(check, moved, ended) == [(started, *_BEGUN), (ended, *_ENDED)]


def test_a_claim_made_before_the_hook_is_held_from_the_commits_made_once_it_takes_it_in(
        check, code):
    """card/7, claimed before dev held the hook, has a commit naming no task; it then merges
    dev, which took the hook in, and makes another: only the commits whose tree holds the hook
    are sent (the spec's item 12)."""
    root, base = code
    before = commit_files(root, _claimed(root, base), "work before the hook", {"a.py": "a\n"})
    onto = _hooked(root, base)
    started = _begun(root, merge(root, before, onto, "Merge origin/dev into card/7"))
    after = commit_files(root, started, "work after the hook", {"b.py": "b\n"})
    ended = _ended(root, after)
    assert _judged(check, onto, ended) == [
        (started, *_BEGUN), (after, "work after the hook", ()), (ended, *_ENDED)]


def test_a_claim_made_before_the_hook_that_rebases_onto_dev_is_held_from_its_first_commit(
        check, code):
    """The same claim REBASED onto dev, which took the hook in, rather than merging it: its
    claim commit and its work before the hook are made again on a tree holding the hook, so
    that work, naming no task, is sent too (``_stamps``'s module docstring)."""
    root, base = code
    onto = _hooked(root, base)
    before = commit_files(root, _claimed(root, onto), "work before the hook", {"a.py": "a\n"})
    started = _begun(root, before)
    after = commit_files(root, started, "work after the hook", {"b.py": "b\n"})
    ended = _ended(root, after)
    assert _judged(check, onto, ended) == [
        (before, "work before the hook", ()), (started, *_BEGUN),
        (after, "work after the hook", ()), (ended, *_ENDED)]


def test_work_a_claim_was_made_on_is_not_sent_and_work_after_it_is(check, code):
    """``quill claim --here``: card/7 claimed on work already started on another branch, which
    no hook judged; that work is not sent, and a commit after the claim naming no task is."""
    root, base = code
    onto = _hooked(root, base)
    started = commit_files(root, onto, "work already started", {"a.py": "a\n"})
    after = commit_files(root, _claimed(root, started), "work after the claim", {"b.py": "b\n"})
    begun_ = _begun(root, after)
    ended = _ended(root, begun_)
    assert _judged(check, onto, ended) == [
        (after, "work after the claim", ()), (begun_, *_BEGUN), (ended, *_ENDED)]


def test_a_commit_rewriting_the_marker_alone_frees_nothing_made_before_it(check, code):
    """A commit of card/7 naming no task, then one rewriting its marker alone, as a claim's
    commit writes it: the claim the rewrite grew from bounds the claim, so the commit before
    the rewrite is still sent, and the rewrite, which builds nothing, is not."""
    root, base = code
    onto = _hooked(root, base)
    loose = commit_files(root, _claimed(root, onto), "work naming no task", {"a.py": "a\n"})
    again = commit_files(root, loose, "the marker rewritten", {marker(7): f"claimed {TUE}\n"})
    started = _begun(root, again)
    ended = _ended(root, started)
    assert _judged(check, onto, ended) == [
        (loose, "work naming no task", ()), (started, *_BEGUN), (ended, *_ENDED)]


def test_a_commit_deleting_the_marker_or_writing_it_beside_work_is_work(check, code):
    """Of card/7's commits naming no task, oldest first: one deleting its marker alone, and
    one rewriting it beside work, are each work, so each is sent; the one adding the marker
    back alone is no work, and frees nothing made before it."""
    root, base = code
    onto = _hooked(root, base)
    deleted = commit_files(root, _claimed(root, onto), "the marker deleted", {marker(7): None})
    added = commit_files(root, deleted, "the marker again", {marker(7): f"claimed {TUE}\n"})
    beside = commit_files(root, added, "work and the marker",
                          {"a.py": "a\n", marker(7): f"claimed {MON}\n"})
    started = _begun(root, beside)
    ended = _ended(root, started)
    assert _judged(check, onto, ended) == [
        (deleted, "the marker deleted", ()), (beside, "work and the marker", ()),
        (started, *_BEGUN), (ended, *_ENDED)]


def test_work_made_on_another_branch_and_merged_into_the_claim_is_sent(check, code):
    """A commit made on a side branch cut from card/7, where the hook judges nothing, then
    merged into card/7: it names no task, and it is sent, though the merge is not."""
    root, base = code
    onto = _hooked(root, base)
    claimed = _claimed(root, onto)
    side = commit_files(root, claimed, "made on a side branch", {"side.py": "side\n"})
    started = _begun(root, claimed)
    ended = _ended(root, merge(root, started, side, "Merge side into card/7"))
    assert sorted(_judged(check, onto, ended)) == sorted([
        (side, "made on a side branch", ()), (started, *_BEGUN), (ended, *_ENDED)])


def test_a_commit_writing_the_marker_alone_and_naming_a_task_is_sent_by_its_name(check, code):
    """A claim's commit names no task (``quill claim`` writes it from objects alone): one that
    rewrites card/7's marker alone and names task 21 is no claim's commit, so it is sent,
    naming task 21, for the door to judge by the name it gives."""
    root, base = code
    onto = _hooked(root, base)
    named = commit_files(root, _claimed(root, onto), "the marker rewritten\n\nTask: plan#21",
                         {marker(7): f"claimed {TUE}\n"})
    started = _begun(root, named)
    ended = _ended(root, started)
    assert _judged(check, onto, ended) == [
        (named, "the marker rewritten", (21,)), (started, *_BEGUN), (ended, *_ENDED)]


def test_a_root_commit_merged_in_from_an_unrelated_history_is_sent(check, code):
    """A commit of no parent whose tree holds the hook, merged into card/7 from a history of
    its own: it names no task, and it is sent, read as no claim of card 7's."""
    root, base = code
    onto = _hooked(root, base)
    built = commit_files(root, onto, "a tree", {"lone.py": "lone\n"})
    lone = run(root, "commit-tree", f"{built}^{{tree}}", "-m", "an unrelated root")
    claimed = _begun(root, _claimed(root, onto))
    tree = run(root, "merge-tree", "--write-tree", "--allow-unrelated-histories", claimed, lone)
    merged = run(root, "commit-tree", tree, "-p", claimed, "-p", lone, "-m", "Merge unrelated")
    ended = _ended(root, merged)
    assert sorted(_judged(check, onto, ended)) == sorted([
        (lone, "an unrelated root", ()), (claimed, *_BEGUN), (ended, *_ENDED)])


def test_a_claim_recording_no_card_of_its_own_sends_no_commit(check, code):
    """card/7 writes task 12's done file but no marker of card 7's: rule 5 refuses the claim
    recording nothing, and the door, asked about the done file, is sent none of the claim's
    commits, whose tasks it judges only for a claim recording its own card."""
    root, base = code
    onto = _hooked(root, base)
    asked = []
    door = answering(asked)
    status, out, _ = check(onto, _ended(root, _begun(root, onto)), "card/7", door=door)
    assert (status, out.splitlines()[1:]) == (1, [verdict("card/7", 0, 1, tasks=1)])
    assert asked == [sent("card/7", (), tasks={12}, done={12})]


def test_a_branch_that_is_no_claim_is_never_held(check, code):
    """A feature branch's commit naming no task, its tree holding the hook: no claim's pull
    request, so it lands, and the door is never asked."""
    root, base = code
    onto = _hooked(root, base)
    feature = commit_files(root, onto, "a feature", {"x.py": "x\n"})
    assert check(onto, feature, "feat/x")[:2] == (0, verdict("feat/x", 0, 0) + "\n")


def test_the_hooks_code_is_the_module_pre_commits_entry_runs():
    """:data:`_stamps.HOOK` is the file this repository holds for the module
    ``.pre-commit-config.yaml``'s hook ``quill-task`` runs: renaming either parts them here."""
    config = yaml.safe_load((REPO / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    hook = next(hook for repo in config["repos"] for hook in repo["hooks"]
                if hook["id"] == "quill-task")
    assert hook["entry"] == f".venv/bin/python -m {commit_hook.__name__}"
    assert _stamps.HOOK == "tools/quill/commit_hook.py"
    assert (REPO / _stamps.HOOK).is_file()
