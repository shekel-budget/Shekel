"""A release due, told to the plan tracker from this computer (:mod:`tools.update.release_told`):
the versions read from throwaway repositories by the one walk, and the plan stood in for."""
from __future__ import annotations

import pytest

from tools.ci.scratch import commit, commit_files, land, repository, run, with_origin
from tools.update import release_told
from tools.update.app import mark
from tools.update.teller import Untaken


def _compose(version, digest):
    """A compose file running postgres at ``version``."""
    return f"    image: postgres:{version}-alpine@sha256:{digest * 64}\n"


@pytest.fixture(name="work")
def _work(tmp_path):
    """A clone whose ``dev`` and ``main`` both pin postgres 18.1."""
    work = repository(tmp_path, "work")
    with_origin(work, commit_files(work, commit(work, "start"), "dev",
                                   {"docker-compose.yml": _compose("18.1", "a")}))
    return work


def test_each_version_waiting_is_told_once_on_a_line_of_its_own(work, capsys):
    """``dev`` moved on ``origin`` alone, so the run's own fetch is what sees it.  The mark is the
    move's, so a later move of the same image is told and this one is not told again."""
    land(work, "dev", {"docker-compose.yml": _compose("18.2", "b")})
    told = []
    assert release_told.main([], root=work, tell=lambda given: told.append(given) or "filed") == 0
    move = (f"docker-compose.yml: postgres 18.1-alpine@sha256:{'a' * 64} -> "
            f"18.2-alpine@sha256:{'b' * 64}")
    assert len(told) == 1
    alert = told[0]
    assert (alert["kind"], alert["place"], alert["marks"], alert["lines"]) == (
        "told", "the next release", [mark(move)], [move])
    assert "only his word starts a release" in alert["body"]
    assert capsys.readouterr().out == ("release due: told the plan: filed\n"
                                       "release due: versions waiting for a release: 1\n")


def test_nothing_waiting_tells_nothing(work, capsys):
    """A change that moves no version waits for no release here."""
    land(work, "dev", {"app/x.py": "b\n"})
    told = []
    assert release_told.main([], root=work, tell=told.append) == 0
    assert not told
    assert capsys.readouterr().out == "release due: versions waiting for a release: 0\n"


def test_tips_that_cannot_be_fetched_tell_nothing_and_fail(work, capsys):
    """Never the copies last fetched: a release may have gone out since."""
    run(work, "remote", "set-url", "origin", str(work / "gone"))
    told = []
    assert release_told.main([], root=work, tell=told.append) == 1
    assert not told
    assert capsys.readouterr().err.startswith("release due: nothing was read: ")


def test_a_plan_that_takes_nothing_fails_the_run(work, capsys):
    """Its reason is the line."""
    land(work, "dev", {"docker-compose.yml": _compose("18.2", "b")})

    def refused(_given):
        """Take nothing."""
        raise Untaken("quill alert exited 2: the plan is down")

    assert release_told.main([], root=work, tell=refused) == 1
    assert capsys.readouterr().err == ("release due: nothing was told: quill alert exited 2: the "
                                       "plan is down\n")
