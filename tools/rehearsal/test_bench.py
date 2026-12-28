"""The bench: a dump restored once and cloned per state, a detached worktree per state, and a
teardown whose census names anything left (step X-cx's K1a-2).

The cases marked ``cluster`` start a real private cluster (``scripts/private_cluster.py``) on
the daemon that module chooses (the rootless one, unless CI sanctions its own), and restore a
dump planted by the conftest's ``dump`` fixture, so they need docker and the test-db image,
whose own ``pg_dump`` and ``pg_restore`` run inside the cluster (``balance:R-BAL327``); the
conftest says where they run.  The rest grade the bench's pure parts on planted inputs.
"""
from __future__ import annotations

import dataclasses
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from tools.ci import gitcmd, repo_root
from tools.rehearsal import bench
from tools.rehearsal.bench import Bench, BenchError


_CREATED = "; Archive created at 2026-10-20 06:07:21 UTC\n"


def test_the_major_a_dump_was_made_by_is_read_from_its_listing():
    """``pg_restore -l`` names the server a custom-format archive came from; its major is the
    first number, a distribution's suffix or not."""
    assert bench.read_listing(
        f";\n{_CREATED};     Dumped from database version: 18.6\n").major == 18
    assert bench.read_listing(
        f"{_CREATED};     Dumped from database version: 16.4 (Ubuntu 16.4-1)\n").major == 16
    with pytest.raises(BenchError, match="not a pg_dump -Fc archive"):
        bench.read_listing(_CREATED)


_MAJOR = ";     Dumped from database version: 18.6\n"


def test_the_instant_a_dump_was_made_is_read_as_utc_and_another_zone_is_refused():
    """The listing's creation time, as the cluster's ``pg_restore`` prints it, is an aware
    UTC instant; no time, or one printed in another zone, is refused by name."""
    assert bench.read_listing(_CREATED + _MAJOR).created == datetime(
        2026, 10, 20, 6, 7, 21, tzinfo=timezone.utc)
    with pytest.raises(BenchError, match="names no time it was created at"):
        bench.read_listing(_MAJOR)
    with pytest.raises(BenchError, match="prints its creation time in EDT, not UTC"):
        bench.read_listing(_CREATED.replace("UTC", "EDT") + _MAJOR)


@pytest.mark.parametrize("created, noon", [
    (datetime(2026, 10, 20, 6, 7, 21, tzinfo=timezone.utc), "2026-10-20T12:00:00-04:00"),
    (datetime(2026, 10, 21, 2, 30, tzinfo=timezone.utc), "2026-10-20T12:00:00-04:00"),
    (datetime(2026, 1, 15, 4, 59, tzinfo=timezone.utc), "2026-01-14T12:00:00-05:00"),
    (datetime(2026, 1, 15, 5, 0, tzinfo=timezone.utc), "2026-01-15T12:00:00-05:00"),
])
def test_the_pinned_instant_is_noon_on_the_civil_day_the_dump_was_made_in_the_zone(created,
                                                                                    noon):
    """Noon in the zone on the dump's civil day THERE, never the UTC day: a dump made at
    02:30 UTC is still the evening before in New York, in summer time and in winter."""
    assert bench.Listing(18, created).noon("America/New_York").isoformat() == noon


def _never() -> dict[str, int]:
    """A reader of the states' pins that fails the case it is called in."""
    raise AssertionError("the states' pins were read")


def test_a_dump_of_the_cluster_s_own_major_passes_with_no_pin_read():
    """180006 is PostgreSQL 18.6, so an 18 dump passes, as before, and no state's pin is
    read."""
    bench.refuse_another_major(18, 180006, _never)


@pytest.mark.parametrize("dump, server, pins", [
    (18, 190000, {"base": 18, "cut": 19}),
    (19, 180006, {"base": 19, "cut": 18}),
], ids=["to a newer major", "back to an older one"])
def test_a_dump_of_another_major_passes_when_the_states_span_the_move(dump, server, pins):
    """The release that moves production to 19: its 18 dump in the cut's 19 cluster (190000
    is 19.0), base pinning 18 and the cut 19.  And one whose files pin 18 again, the way back
    (``docs/runbook/2_deployment.md`` 2.7): a 19 dump in the cut's 18 cluster."""
    bench.refuse_another_major(dump, server, lambda: pins)


@pytest.mark.parametrize("dump, server, pins, named", [
    (18, 190000, {"base": 18, "cut": 18}, "base 18, cut 18"),
    (17, 190000, {"base": 18, "cut": 19}, "base 18, cut 19"),
    (18, 190000, {"cut": 19}, "cut 19"),
    (17, 180006, {"cut": 18}, "cut 18"),
    (19, 180006, {"base": 18, "cut": 18}, "base 18, cut 18"),
    (19, 180006, {"base": 19, "cut": 19}, "base 19, cut 19"),
], ids=["a cut behind a dev that moved, rehearsed from the moved tree", "a third major",
        "one state", "an older major and no move", "a newer major and no move",
        "a cut ahead of the tree it is rehearsed from"])
def test_a_dump_the_states_do_not_span_is_refused_naming_every_major(dump, server, pins, named):
    """A dump of another major than the cluster's, newer or older, whose major no state pins,
    or whose cluster's major none does, is refused before it is restored, naming the dump's,
    the cluster's and each state's."""
    with pytest.raises(BenchError, match=(
            f"^the dump was made by PostgreSQL {dump} and the cluster runs PostgreSQL "
            f"{server // 10_000}, and the states pin {named}; a dump of another major than the "
            "cluster's is restored only when one state pins its major and one the cluster's")):
        bench.refuse_another_major(dump, server, lambda: pins)


_DIGEST = "@sha256:" + "a" * 64


def _planted(compose: str | None, onto: str = "") -> str:
    """A commit, on no branch, whose tree is ``onto``'s (HEAD's when given, else empty) with
    its ``docker-compose.yml`` holding ``compose``, or holding none when None."""
    listed = gitcmd.git(repo_root.REPO, "ls-tree", onto) if onto else ""
    entries = [line for line in listed.splitlines()
               if not line.endswith("\tdocker-compose.yml")]
    if compose is not None:
        blob = gitcmd.git(repo_root.REPO, "hash-object", "-w", "--stdin", stdin=compose).strip()
        entries.append(f"100644 blob {blob}\tdocker-compose.yml")
    tree = gitcmd.git(repo_root.REPO, "mktree", stdin="".join(f"{entry}\n" for entry in entries))
    return gitcmd.git(repo_root.REPO, "-c", "user.name=rehearsal bench case",
                      "-c", "user.email=rehearsal@invalid", "commit-tree", "--no-gpg-sign",
                      "-p", "HEAD", "-m", "a planted pin", tree.strip()).strip()


def _pinning(tag: str) -> str:
    """A compose file's text whose database runs postgres ``tag``, pinned by digest."""
    return f"services:\n  db:\n    image: postgres:{tag}{_DIGEST}\n"


def test_each_state_s_major_is_read_from_its_revision_s_compose_file():
    """Each state's revision's own ``docker-compose.yml``, by the pin's one reader: base's
    18 and the cut's 19, as the release that moves production would give them."""
    assert bench.pinned_majors({"base": _planted(_pinning("18-alpine")),
                                "cut": _planted(_pinning("19.0-alpine"))}) == {
        "base": 18, "cut": 19}


def test_a_state_whose_revision_pins_no_build_is_refused_by_name():
    """A revision whose compose file pins no postgres build by digest, or that holds no compose
    file, is refused naming the state and its revision, never read as some major."""
    unpinned = _planted("services:\n  db:\n    image: postgres:18-alpine\n")
    with pytest.raises(BenchError, match=(
            f"^state base's revision '{unpinned}': postgres_pin.py exited 1: ERROR: "
            "docker-compose.yml pins 0 postgres images by digest, not one")):
        bench.pinned_majors({"base": unpinned, "cut": _planted(_pinning("19-alpine"))})
    absent = _planted(None)
    with pytest.raises(BenchError, match=(
            f"^state base's revision '{absent}' gives no docker-compose.yml, so the "
            "PostgreSQL major it pins is not known: git show ")):
        bench.pinned_majors({"base": absent})


def test_states_are_name_revision_pairs_each_named_once():
    """A state's name becomes a database and a directory name, so it is held to both."""
    assert bench.parse_states(["base=origin/main", "cut=HEAD"]) == {
        "base": "origin/main", "cut": "HEAD"}
    for given in (["base"], ["=HEAD"], ["base="], ["Base=HEAD"], ["1st=HEAD"], ["a-b=HEAD"],
                  ["../x=HEAD"], ["a" * 31 + "=HEAD"]):
        with pytest.raises(BenchError, match="is not <name>=<revision>"):
            bench.parse_states(given)
    with pytest.raises(BenchError, match="given twice"):
        bench.parse_states(["base=HEAD", "base=HEAD~1"])
    with pytest.raises(BenchError, match="no state given"):
        bench.parse_states([])


def _tree_with(root: Path, dockerfile: str) -> Path:
    """A planted tree holding only ``dockerfile`` as its ``Dockerfile``."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    return root


@pytest.mark.parametrize("shell", [None, "en_US.UTF-8"])
@pytest.mark.parametrize("daemon", ["", "unix:///run/user/1000/docker.sock"])
def test_the_image_builder_runs_under_the_locale_its_tree_pins_whatever_the_shell_has(
        tmp_path, monkeypatch, shell, daemon):
    """finding#2900: the builder hands its template builder the locale it is given, and
    that builder's ``create_app`` refuses any but the image's.  So the tree's ``Dockerfile``
    value is given over a shell with none (this host's) or another, a sentinel so a value
    the bench spelled itself would fail here; ``DOCKER_HOST`` names the daemon only when the
    cluster module named one, and the rest of the shell's environment is kept."""
    if shell is None:
        monkeypatch.delenv("LC_ALL", raising=False)
    else:
        monkeypatch.setenv("LC_ALL", shell)
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.setenv("SHEKEL_ALLOW_HOST_DOCKER", "kept")
    tree = _tree_with(tmp_path, "FROM x\nENV PSYCOPG_IMPL=c\nENV LC_ALL=xx_XX.pinned\n")
    given = bench.builder_environment(tree, daemon)
    assert given["LC_ALL"] == "xx_XX.pinned"
    assert given.get("DOCKER_HOST") == (daemon or None)
    assert given["SHEKEL_ALLOW_HOST_DOCKER"] == "kept"
    assert "PSYCOPG_IMPL" not in given


def test_a_tree_whose_dockerfile_pins_no_locale_or_is_absent_is_refused_by_name(tmp_path):
    """No locale is guessed: a tree pinning none, or holding no ``Dockerfile``, stops the
    bench before the builder runs."""
    with pytest.raises(BenchError, match="Dockerfile pins no LC_ALL, so the locale"):
        bench.builder_environment(_tree_with(tmp_path / "a", "FROM x\n"), "")
    with pytest.raises(BenchError, match="cannot give its image's environment: "):
        bench.builder_environment(tmp_path / "b", "")


def test_an_env_of_an_earlier_stage_is_not_read(tmp_path):
    """The image runs its last stage, so that stage's ``ENV`` alone is its environment: a
    builder stage's ``LC_ALL``, which the last stage sets otherwise, and its continued
    ``ENV``, a form the kit does not read, as the repository's own builder stage has, are not
    read.  A comment line in the last stage is not an instruction, and a quoted value is read
    as written."""
    tree = _tree_with(tmp_path, "FROM x AS builder\nENV UV_LINK_MODE=copy \\\n"
                                "    UV_PYTHON_DOWNLOADS=never\nENV LC_ALL=xx_XX.builder\n"
                                'FROM y\n# ENV TZ=UTC\nENV PATH="/opt/venv/bin:$PATH"\n'
                                "RUN true\nENV LC_ALL=C.UTF-8\n")
    assert bench.dockerfile_environment(tree) == {"PATH": '"/opt/venv/bin:$PATH"',
                                                  "LC_ALL": "C.UTF-8"}


@pytest.mark.parametrize("env", [
    "ENV TZ=America/New_York \\\n    LC_ALL=C.UTF-8",
    "ENV TZ=America/New_York\\\n    LC_ALL=C.UTF-8",
    "ENV TZ=America/New_York LC_ALL=C.UTF-8",
    "ENV TZ America/New_York",
], ids=["a continued line", "a continued line, its backslash on the value", "several pairs",
        "ENV NAME value"])
def test_an_env_of_the_last_stage_in_another_form_is_refused_by_name(tmp_path, env):
    """Docker reads each of these forms, and a one-line reader would skip or misread it: the
    kit reads one ``NAME=value`` on one line, so any other ``ENV`` of the stage the image runs
    is refused, naming the file and the instruction, rather than leaving a variable unread."""
    tree = _tree_with(tmp_path, f"FROM x\nENV PSYCOPG_IMPL=c\n{env}\n")
    with pytest.raises(BenchError, match=r"Dockerfile sets its image's environment by 'ENV TZ"
                                         r".*, not one NAME=value on one line"):
        bench.dockerfile_environment(tree)


def test_the_bench_builds_its_image_under_this_tree_s_pinned_locale(monkeypatch):
    """The wiring: :func:`bench.image_tag` runs this tree's builder in the environment its
    ``Dockerfile`` gives, production's ``C.UTF-8``, on the daemon the cluster module named,
    from a shell with no ``LC_ALL``, and from this checkout, whichever folder the kit was
    started in, since the builder is a module of it."""
    monkeypatch.delenv("LC_ALL", raising=False)
    seen: dict[str, str] = {}

    def builder(argv: list[str], env: dict[str, str] | None = None, *,
                cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        """Answer as ``build_test_db_image.py --json`` does, recording its environment."""
        assert (argv[1:], cwd) == (["-m", "scripts.build_test_db_image", "--json"], repo_root.REPO)
        assert env is not None
        seen.update(env)
        return subprocess.CompletedProcess(argv, 0, '{"tag": "shekel-test-db:k"}\n', "")

    monkeypatch.setattr(bench, "cluster", lambda *args: "unix:///chosen.sock\n")
    monkeypatch.setattr(bench, "run", builder)
    assert bench.image_tag() == "shekel-test-db:k"
    assert (seen["LC_ALL"], seen["DOCKER_HOST"]) == ("C.UTF-8", "unix:///chosen.sock")


def _side(root: Path) -> Path:
    """A planted side's tree: this checkout's own ``pyproject.toml`` and ``uv.lock``, which
    ``uv export --frozen`` reads with no network."""
    root.mkdir(parents=True, exist_ok=True)
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copyfile(repo_root.REPO / name, root / name)
    return root


def test_a_side_s_pins_are_its_locked_runtime_set_and_its_rehearsal_group(tmp_path):
    """The side's lock's pins for its runtime set and its ``rehearsal`` group, every pin with
    its sha256, and none of the dev tools, the server or the build tools, which uv installs
    only where it builds (ruling#2494).  The text names no path, so two sides with one
    lock give one text, and one cache key."""
    pins = bench.side_pins(_side(tmp_path / "a"))
    names = set(re.findall(r"^([a-z0-9][a-z0-9._-]*)==", pins, re.MULTILINE))
    assert {"flask", "psycopg", "psycopg-c", "time-machine"} <= names
    assert names.isdisjoint({"pytest", "pylint", "playwright", "pre-commit", "gunicorn",
                             "setuptools", "wheel"})
    entries = re.split(r"\n(?=\S)", pins.strip())
    assert len(entries) == len(names)
    assert all("--hash=sha256:" in entry for entry in entries)
    assert str(tmp_path) not in pins
    assert bench.side_pins(_side(tmp_path / "b")) == pins


def test_a_side_with_no_lock_or_one_uv_cannot_read_is_refused_by_name(tmp_path):
    """A tree with no ``uv.lock`` is a revision before the lock, and one whose lock uv cannot
    export is quoted."""
    with pytest.raises(BenchError, match="holds no uv.lock, so it is a revision before the lock"):
        bench.side_pins(tmp_path / "c")
    broken = _side(tmp_path / "d")
    (broken / "uv.lock").write_text("not a lock\n", encoding="utf-8")
    with pytest.raises(BenchError, match="uv could not export .* \\(exit 2\\): "):
        bench.side_pins(broken)


@dataclasses.dataclass
class _Builds:
    """Each ``uv sync`` a stand-in for uv was asked, and the venv each was pointed ``into``; every
    one exits ``status``."""

    syncs: list[list[str]] = dataclasses.field(default_factory=list)
    into: list[str] = dataclasses.field(default_factory=list)
    status: int = 0


@pytest.fixture(name="builds")
def _builds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Builds:
    """A throwaway ``XDG_CACHE_HOME``, and :func:`bench.run` standing in for uv: a ``uv sync`` is
    recorded and its venv's directory made as uv would; any other command (``uv export``) runs for
    real."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    builds, real = _Builds(), bench.run

    def run(argv: list[str], env: dict[str, str] | None = None,
            **given: object) -> subprocess.CompletedProcess[str]:
        """Record a sync and answer as uv would; run anything else."""
        if argv[:2] != ["uv", "sync"]:
            return real(argv, env, **given)
        assert env is not None
        builds.syncs.append(argv)
        builds.into.append(env["UV_PROJECT_ENVIRONMENT"])
        (Path(env["UV_PROJECT_ENVIRONMENT"]) / "bin").mkdir(parents=True, exist_ok=True)
        return subprocess.CompletedProcess(argv, builds.status, "", "uv said no\n")

    monkeypatch.setattr(bench, "run", run)
    return builds


def test_a_venv_is_built_once_for_its_pins_and_then_reused_untouched(tmp_path, builds):
    """The first call builds: uv syncs the side's lock into the cached venv under this
    interpreter, once, with the ``rehearsal`` group, and marks it built with its pins.  The
    second, for a side with the same pins, syncs nothing."""
    base = _side(tmp_path / "base")
    python = bench.venv_for(base)
    venv = python.parent.parent
    sync = ["uv", "sync", "--locked", "--no-install-project", "--no-default-groups"]
    side = ["--python", sys.executable, "--project", str(base)]
    assert builds.syncs == [[*sync, "--group", "rehearsal", *side]]
    assert builds.into == [str(venv)]
    assert (venv / ".rehearsal-built").read_text(encoding="utf-8") == bench.side_pins(base)
    assert bench.venv_for(_side(tmp_path / "cut")) == python
    assert len(builds.syncs) == 1


def test_a_venv_whose_build_did_not_finish_is_built_again(tmp_path, builds):
    """A venv directory with no marker, what a killed build leaves, is removed and rebuilt."""
    python = bench.venv_for(_side(tmp_path / "base"))
    venv = python.parent.parent
    (venv / ".rehearsal-built").unlink()
    (venv / "half-installed").write_text("", encoding="utf-8")
    assert bench.venv_for(_side(tmp_path / "base")) == python
    assert len(builds.syncs) == 2 and not (venv / "half-installed").exists()
    assert (venv / ".rehearsal-built").is_file()


def test_a_venv_uv_could_not_install_is_named_and_never_marked_built(tmp_path, builds):
    """uv's refusal is quoted and the venv is left unmarked, so the next run rebuilds it."""
    builds.status = 1
    with pytest.raises(BenchError, match="uv could not install .* \\(exit 1\\):\nuv said no"):
        bench.venv_for(_side(tmp_path / "base"))
    assert len(builds.syncs) == 1
    assert not list((tmp_path / "cache").rglob(".rehearsal-built"))


def test_a_dump_that_cannot_be_opened_is_refused_by_name_before_any_tool_runs(tmp_path,
                                                                              monkeypatch):
    """The bench opens the dump itself, to hand it to the cluster's ``pg_restore`` on its
    standard input, so a dump it cannot open fails the bench naming it, with no tool run in
    the cluster and the cluster it started stopped.  The cluster module is a stand-in that
    answers each command and records it."""
    commands: list[str] = []

    def cluster_module(argv: list[str], **_given: object) -> subprocess.CompletedProcess[str]:
        """Answer as ``private_cluster.py`` would, recording which command it was given."""
        commands.append(argv[2])
        said = {"token": "01" * 16 + "\n", "start": f"{tmp_path}/sockets\nc0ffee\n"}
        return subprocess.CompletedProcess(argv, 0, said.get(argv[2], ""), "")

    monkeypatch.setattr(bench, "image_tag", lambda: "stub-image:test")
    monkeypatch.setattr(bench, "run", cluster_module)
    absent = tmp_path / "absent.dump"
    with pytest.raises(BenchError) as refused:
        with Bench(absent, {"cut": "HEAD"}):
            pass
    assert str(refused.value).startswith(f"the dump {absent} cannot be read: [Errno 2] No such")
    assert commands == ["token", "start", "stop"]


def _containers() -> str:
    """The ids of every container a bench of this process started, running or not, asked of
    the daemon the cluster module chose: asked of docker's default, a plain run would ask
    the system daemon about a cluster on the rootless one, and find nothing."""
    chosen = bench.cluster("daemon").strip()
    return subprocess.run(["docker", "ps", "--all", "--quiet", "--filter",
                           f"name=shekel-rehearsal-{os.getpid()}-"],
                          check=True, capture_output=True, text=True,
                          env={**os.environ, "DOCKER_HOST": chosen} if chosen else None).stdout


def _left_nothing(made: Bench) -> None:
    """Nothing the bench made is left: no container, socket directory, worktree or listing."""
    assert _containers() == ""
    assert made.cluster is not None and not made.cluster.socket_dir.exists()
    listed = gitcmd.git(repo_root.REPO, "worktree", "list", "--porcelain")
    for state in made.made.values():
        assert not state.worktree.parent.exists(), state.worktree.parent
        assert f"worktree {state.worktree}\n" not in listed


def _commit_of_head_s_tree() -> str:
    """A second commit the bench can build, which every checkout holds whatever its depth: a
    commit of HEAD's own tree, HEAD its parent, on no branch.  Not ``HEAD~1``: a revision
    before the lock is refused, and so is ``dev``'s tip in the pull request that brings it."""
    return gitcmd.git(repo_root.REPO, "-c", "user.name=rehearsal bench case",
                      "-c", "user.email=rehearsal@invalid", "commit-tree", "--no-gpg-sign",
                      "-p", "HEAD", "-m", "the bench case's cut", "HEAD^{tree}").strip()


@pytest.mark.cluster
def test_a_bench_restores_the_dump_clones_it_per_state_and_leaves_nothing(dump):
    """Each state's clone holds the dump's rows and its worktree the state's commit; the two
    states' pins are one, so they share one venv; after it, nothing is left, and every part
    was timed."""
    head = gitcmd.git(repo_root.REPO, "rev-parse", "HEAD").strip()
    cut = _commit_of_head_s_tree()
    made = Bench(dump, {"base": head, "cut": cut})
    with made:
        assert made.listing is not None
        assert abs(datetime.now(timezone.utc) - made.listing.created) < timedelta(hours=1)
        assert {name: state.commit for name, state in made.made.items()} == {
            "base": head, "cut": cut}
        assert made.made["base"].python == made.made["cut"].python
        for state in made.made.values():
            assert gitcmd.git(state.worktree, "rev-parse", "HEAD").strip() == state.commit
            assert gitcmd.git(state.worktree, "status", "--porcelain") == ""
            with psycopg.connect(state.url) as connection:
                assert connection.execute("SELECT id, amount FROM ledger ORDER BY id").fetchall() \
                    == [(1, Decimal("12.34")), (2, Decimal("0.01"))]
            imported = subprocess.run([str(state.python), "-c", "import flask, time_machine"],
                                      check=False, capture_output=True, text=True)
            assert imported.returncode == 0, imported.stderr
    _left_nothing(made)
    assert set(made.timings) == {"image", "start", "restore", "clone base", "worktree base",
                                 "venv base", "clone cut", "worktree cut", "venv cut",
                                 "teardown"}


@pytest.mark.cluster
def test_a_question_is_asked_by_the_cluster_s_psql_which_may_write_nothing(dump, tmp_path):
    """What it answers is in the file, its own ``\\echo`` among it.  One that would write, or
    whose later statement fails, is refused by name, the file saying why, and changes nothing."""
    asks = {"held": "\\echo == rows\nSELECT count(*) FROM ledger;\n",
            "writes": "DELETE FROM ledger;\n",
            "misnames": "SELECT 1;\nSELECT * FROM absent;\nSELECT 2;\n"}
    for name, asked in asks.items():
        (tmp_path / f"{name}.sql").write_text(asked, encoding="utf-8")
    with Bench(dump, {"base": "HEAD"}) as made:
        base = made.made["base"]
        made.ask(base.database, tmp_path / "held.sql", tmp_path / "held.txt")
        held = (tmp_path / "held.txt").read_text(encoding="utf-8")
        assert "== rows\n count \n-------\n     2\n" in held
        for name, why in (("writes", "cannot execute DELETE in a read-only transaction"),
                          ("misnames", 'relation "absent" does not exist')):
            written = tmp_path / f"{name}.txt"
            with pytest.raises(BenchError, match=rf"^{name}\.sql could not be answered \(psql "
                                                 rf"exited 3\): \S+/{name}\.txt says why$"):
                made.ask(base.database, tmp_path / f"{name}.sql", written)
            assert why in written.read_text(encoding="utf-8")
        with psycopg.connect(base.url) as connection:
            assert connection.execute("SELECT count(*) FROM ledger").fetchone() == (2,)


@pytest.mark.cluster
def test_a_ctrl_c_inside_the_bench_still_leaves_nothing(dump):
    """A KeyboardInterrupt in the caller's body tears the bench down all the same."""
    made = Bench(dump, {"cut": "HEAD"})
    with pytest.raises(KeyboardInterrupt), made:
        raise KeyboardInterrupt
    _left_nothing(made)


def _one_major_behind(monkeypatch: pytest.MonkeyPatch) -> None:
    """Read every dump's listing as made by the major before the one that made it: the planted
    dump is the cluster's own major, and no older server is at hand to make one."""
    real = bench.read_listing
    monkeypatch.setattr(bench, "read_listing", lambda listing: dataclasses.replace(
        real(listing), major=real(listing).major - 1))


@pytest.mark.cluster
def test_a_dump_one_major_behind_is_restored_when_the_states_span_the_move(dump, monkeypatch):
    """The move's wiring, on the cluster's real server and each state's real compose file: a
    dump read as the major before the cluster's, base at HEAD's tree with its postgres pin a
    major back, and the cut at HEAD.  The dump is restored and both states are made from it."""
    _one_major_behind(monkeypatch)
    compose = gitcmd.git(repo_root.REPO, "show", "HEAD:docker-compose.yml")
    behind = re.sub(r"^( *image: *postgres:)(\d+)",
                    lambda found: f"{found[1]}{int(found[2]) - 1}", compose, flags=re.M)
    assert behind != compose
    base = _planted(behind, onto="HEAD")
    made = Bench(dump, {"base": base, "cut": "HEAD"})
    with made:
        assert made.listing is not None and made.made["base"].commit == base
        with psycopg.connect(made.made["base"].url) as connection:
            assert connection.info.server_version // 10_000 == made.listing.major + 1
            assert connection.execute("SELECT id, amount FROM ledger ORDER BY id").fetchall() \
                == [(1, Decimal("12.34")), (2, Decimal("0.01"))]
    _left_nothing(made)


@pytest.mark.cluster
def test_a_dump_one_major_behind_is_refused_when_no_state_pins_its_major(dump, monkeypatch):
    """The same dump with the cut alone, which pins the cluster's major: refused before any
    state is made, naming each major, and nothing is left."""
    _one_major_behind(monkeypatch)
    made = Bench(dump, {"cut": "HEAD"})
    with pytest.raises(BenchError, match=r"^the dump was made by PostgreSQL (\d+) and the "
                                         r"cluster runs PostgreSQL \d+, and the states pin "
                                         r"cut \d+; a dump of another major than the "
                                         r"cluster's is restored only when one state pins its "
                                         r"major and one the cluster's"):
        with made:
            pass
    assert not made.made
    _left_nothing(made)


@pytest.mark.cluster
def test_a_state_that_cannot_be_made_tears_down_what_was(dump):
    """A revision git cannot resolve fails the bench by name, after the first state, the
    cluster and the restore were made; none of them is left."""
    made = Bench(dump, {"base": "HEAD", "cut": "no-such-revision"})
    with pytest.raises(BenchError, match="state cut's worktree at 'no-such-revision'"):
        with made:
            pass
    _left_nothing(made)


@pytest.mark.cluster
def test_a_worktree_the_teardown_could_not_remove_is_named(dump, monkeypatch):
    """A planted leftover, a worktree whose removal is skipped and the scratch directory kept,
    is named by the census, never passed as clean.  The case then removes both itself."""
    monkeypatch.setattr(Bench, "_remove_worktree", lambda self, worktree: None)
    monkeypatch.setattr(bench.shutil, "rmtree", lambda path, ignore_errors=False: None)
    made = Bench(dump, {"cut": "HEAD"})
    with pytest.raises(BenchError, match="the teardown left something") as refused:
        with made:
            pass
    monkeypatch.undo()
    worktree = made.made["cut"].worktree
    assert f"git still lists worktree {worktree}" in str(refused.value)
    assert f"{worktree.parent} survived teardown" in str(refused.value)
    gitcmd.git(repo_root.REPO, "worktree", "remove", "--force", str(worktree))
    bench.shutil.rmtree(worktree.parent)
    _left_nothing(made)


@pytest.mark.cluster
def test_the_command_line_brings_a_bench_up_and_reports_each_part(dump, capsys):
    """``python -m tools.rehearsal.bench`` exits 0, naming each state and each part's time."""
    assert bench.main(["--dump", str(dump), "--state", "cut=HEAD"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("state cut: ") and out.endswith("teardown left nothing\n")
    assert "\nrestore: " in out and "\nclone cut: " in out
