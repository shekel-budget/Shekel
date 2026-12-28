"""The git histories CI's landing check is tested over, the plan tracker's door it asks, and the
one way its tests judge one.

Shared by ``test_landing.py`` (rules 1-7), ``test_landing_done.py`` (rule 8),
``test_landing_tasks.py`` (a task's done file), ``test_landing_doing.py`` (the file naming a
card's task in progress), ``test_landing_stamps.py`` (the commit hook's backstop) and
``test_landing_findings.py`` (a finding's marker, and the findings a claim's card owes), so each
history is spelled once.  Every history is a throwaway repository's (:mod:`tools.ci.scratch`),
its markers written as files and its merges REAL ones (:func:`merge`: git's three-way merge,
two parents), judged as CI judges one: the merge of the pull request's head into its base's tip
(:func:`judging`).  Rule 7 is the plan tracker's to judge, at its ``/ci/landing`` door, so the
door is a stand-in (:class:`Door`) keeping git's facts of each merge it is asked about
(:class:`_ci_door.Merge`, spelled by :func:`sent`) and answering what a test gives it: the
tests grade the facts each history sends and how each answer ends, and the tracker's own tests
grade the sentences it answers (``shekel-tracker:tests/test_landing.py``).  The door's client
on the wire is graded apart (``test__ci_door.py``, ``tools/ci/test_plan_door.py``).  Nothing here
calls GitHub or the door.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from tools.ci.scratch import commit, commit_files, point_dev, point_main, repository, run
from tools.quill._ci_door import Merge
from tools.quill._names import doing_file, marker, task_file
from tools.quill.landing import PullRequest, main

#: When the tests' claims are made, and when a later one is.
MON, TUE = "2026-10-19T13:00:00Z", "2026-10-20T09:30:00Z"


def answering(asked: list[Merge], *refusals: str, fails: Exception | None = None
              ) -> Callable[[Merge], list[str]]:
    """The plan tracker's door as a test stands it in for :func:`_ci_door.refusals`: it keeps
    git's facts of each merge it is asked about in ``asked``, and answers ``refusals``, rule 7's
    sentences as the door would, or raises ``fails`` (a :class:`plan_door.DoorError`, or the
    ``NotSet`` of a secret the request lacks)."""
    def door(facts: Merge) -> list[str]:
        """Keep ``facts``; answer as given."""
        asked.append(facts)
        if fails is not None:
            raise fails
        return list(refusals)

    return door


def never(facts):
    """A door no test may ask: rule 7 is asked only when a card or a task must be judged."""
    raise AssertionError(f"the door was asked: {facts}")


def sent(head, records, **facts):
    """Git's facts of a merge from ``head`` recording the cards ``records``, as the check sends
    them to the door (:func:`landing.sent`): each other fact as ``facts`` names it, and none
    where it names none, but ``shipped``, which is ``records`` unless named, as AFTER holds
    every marker M writes in each history that sends one.  (A history whose AFTER drops a
    marker M writes sends a body the door refuses as CI's defect: step plan#4295.)"""
    return replace(Merge(head, frozenset(records), frozenset(), frozenset(), frozenset(), (),
                         frozenset(records)), **facts)


def start(parent):
    """A repository under ``parent`` whose ``origin/dev`` and ``origin/main`` hold one base
    commit (its ``app.py``, and a ``.dockerignore`` of ``*``), the start of every history; the
    repository and the base.  An image built from it holds nothing, so production changes
    with no file these histories write and the landing check's rule 9 passes every change
    (``test_landing_image.py`` grades that rule): each test here grades rules 1-8 alone."""
    root = repository(parent)
    base = commit_files(root, commit(root, "root"), "base",
                        {"app.py": "base\n", ".dockerignore": "*\n"})
    point_dev(root, base)
    point_main(root, base)
    return root, base


def merge(root, first, second, message="merge"):
    """``second`` merged into ``first`` as git's three-way merge writes it: a commit of the
    two, ``first`` its first parent; its sha."""
    tree = run(root, "merge-tree", "--write-tree", first, second)
    return run(root, "commit-tree", tree, "-p", first, "-p", second, "-m", message)


def claim(root, on, number, when=MON):
    """Card ``number``'s branch as ``quill claim`` starts it on ``on`` and its session builds
    it: the claim commit adding the marker ``claimed <when>``, then a commit of its work; the
    claim commit and the branch's tip."""
    claimed = commit_files(root, on, f"claim plan#{number}", {marker(number): f"claimed {when}\n"})
    return claimed, commit_files(root, claimed, f"work {number}", {f"w{number}.txt": "work\n"})


def begun(root, on, card, task):
    """Task ``task`` begun on ``on``, as ``quill start`` begins it on ``card/<card>``: a commit
    naming it by its trailer and writing the card's file ``plan/doing/<card>`` to name it
    (ruling plan#2009); its sha."""
    return commit_files(root, on, f"start plan#{task}: a piece\n\nTask: plan#{task}",
                        {doing_file(card): f"plan#{task}\n"})


def piece(root, on, task, when=MON):
    """The commit on ``on`` finishing task ``task``: its work, and its done file as ``quill
    task-file`` writes it, ``done <when>``; its sha."""
    return commit_files(root, on, f"task plan#{task}",
                        {f"t{task}.txt": "work\n", task_file(task): f"done {when}\n"})


def built(root, on, card, *tasks, when=MON):
    """Card ``card``'s claim on ``on``, claimed at ``when`` (:func:`claim`), then each of
    ``tasks`` begun (:func:`begun`) and finished (:func:`piece`, ``done <when>``); the
    branch's tip."""
    tip = claim(root, on, card, when)[1]
    for task in tasks:
        tip = piece(root, begun(root, tip, card, task), task, when)
    return tip


def landed(root, onto, number, when=MON):
    """Card ``number`` claimed on ``onto`` and its branch merged into it, as its queue lands
    it; the merge."""
    return merge(root, onto, claim(root, onto, number, when)[1], f"Merge card/{number}")


def undone(root, on, number, *tasks):
    """A revert on ``on`` of card ``number``'s landing: its marker and work deleted, and where
    it landed with ``tasks`` built (:func:`built`), its file naming its task in progress and
    each task's work and done file too."""
    files = {marker(number): None, f"w{number}.txt": None}
    if tasks:
        files[doing_file(number)] = None
    for task in tasks:
        files |= {f"t{task}.txt": None, task_file(task): None}
    return commit_files(root, on, f"Revert plan#{number}", files)


def pull(head, sha, base="dev"):
    """A read of the pull request of branch ``head`` (None: another repository's) at ``sha``
    into ``base``, as :func:`landing.pull_request` makes one."""
    return lambda number: PullRequest(number, base, head, sha)


def judging(capsys, root):
    """The check run over the merge-queue group of pull request #600 in ``root``, as a test
    calls it: with ``onto``, the tip of ``base``, branch ``head`` at ``head_sha``, and ``door``,
    which judges rule 7 (:class:`Door`, or :func:`never`), it judges GitHub's merge of the two
    and answers its exit status, output and error, as pytest's ``capsys`` captured them."""
    def _judge(onto, head_sha, head, base, door):
        """Judge pull request #600 of ``head`` into ``base`` (:func:`judging`)."""
        (point_dev if base == "dev" else point_main)(root, onto)
        merged = merge(root, onto, head_sha, f"Merge pull request #600 from {head}")
        status = main(["merge_group", merged,
                       f"refs/heads/gh-readonly-queue/{base}/pr-600-{onto}"],
                      door, pull(head, head_sha, base), root)
        out = capsys.readouterr()
        return status, out.out, out.err

    return _judge


def verdict(head, changes, refused, base="dev", tasks=0):
    """The check's last line for pull request #600 of branch ``head`` into ``base``, which
    writes or deletes ``changes`` ship markers and ``tasks`` task done files."""
    files = f", {tasks} task done file change(s)" if tasks else ""
    return (f"landing check: pull request #600 into {base} from {head}: {changes} ship marker "
            f"change(s){files}, {refused} refused")
