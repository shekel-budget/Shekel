"""Architecture test: CI's shards run every collected test exactly once.

Plan step **bank_import:X-gy**, ledger **BI-496**.  CI splits the suite across
parallel jobs, each running the share :mod:`tests._shard` assigns it.  A split
that silently dropped a test would pass every job green while grading nothing
for that test, and one that ran a test twice would hide nothing but mean the
shards were not what they claim.  So this file grades the two claims the
module makes about itself:

1. **A partition by construction.**  For any collection and any shard count,
   every item lands in exactly one shard -- and an item one job collects that
   another does not moves no OTHER item, which is what a position-based split
   gets wrong.
2. **The same answer in every process.**  The node id is hashed with SHA-256,
   not the per-process-salted ``hash()``, so every CI job computes one split.  The
   pinned table below was cross-checked with coreutils ``sha256sum`` for two
   of its keys (2026-09-22 and 2026-11-13), so it is not the implementation
   grading itself.

A further class holds ``ci.yml`` and the calendar sweep to the wiring the claims
depend on: each shard job is handed ITS OWN index (a constant would run one twelfth
of the suite twelve times, every job green), every index of its count (ruling#5708),
the container tests still run in ``ci.yml``, and no workflow brings back a second
cluster configuration (ruling ``bank_import:R-BI40``).

The live suite's own partition was proven on the hosted runner: a prototype of
this module ran six shards of 15,166 items, exactly the runner's collection of
that tree with none in two (2026-09-22, run 35808935180), and THIS module's
six shards ran 15,236 items there, exactly the local collection of this tree
(run 35815066395, the pre-commit dress rehearsal).  That is the measurement;
this file is what keeps the mechanism honest after it.
"""

import argparse
import re
import shlex

import pytest
import yaml

from tests._repo_root import REPO_ROOT
from tests._shard import SHARD_ENV, apply_shard, parse_shard, shard_of

_SUITE = REPO_ROOT / "tests"
_WORKFLOWS = REPO_ROOT / ".github" / "workflows"


class _Item:
    """The one attribute of a pytest item the sharder reads, and nothing else."""

    def __init__(self, nodeid):
        """Hold a node id."""
        self.nodeid = nodeid


class _Hook:
    """Records what ``pytest_deselected`` was told."""

    def __init__(self):
        """Start with no deselection reported."""
        self.calls = []

    def pytest_deselected(self, items):
        """Record one deselection report."""
        self.calls.append(list(items))


class _Config:
    """A config whose only used surface is ``hook.pytest_deselected``."""

    def __init__(self):
        """Carry a recording hook."""
        self.hook = _Hook()


def _suite():
    """A synthetic collection: 240 items over twelve files.

    The ids span twelve files so the split sees many prefixes, not one.
    """
    return [
        _Item(f"tests/test_f{f}.py::TestC::test_{t}")
        for f in range(12) for t in range(20)
    ]


def _shards(items, total):
    """Run every shard of ``total`` over a fresh copy of ``items``."""
    shards = []
    for index in range(total):
        kept = list(items)
        apply_shard(_Config(), kept, f"{index}/{total}")
        shards.append(kept)
    return shards


class TestEveryItemRunsInExactlyOneShard:
    """Claim 1: the shards partition whatever was collected."""

    @pytest.mark.parametrize("total", [1, 2, 3, 6, 8])
    def test_the_shards_cover_the_collection_and_never_overlap(self, total):
        """Union is the collection; the sizes sum to it, so no item is in two.

        240 items: the per-shard sizes must sum to exactly 240 and their id
        sets must union to all 240 ids.
        """
        items = _suite()
        shards = _shards(items, total)
        ids = [item.nodeid for shard in shards for item in shard]
        assert len(ids) == 240
        assert sorted(ids) == sorted(item.nodeid for item in items)

    def test_an_item_only_one_job_collected_moves_no_other_item(self):
        """Adding an item changes no existing item's shard.

        A position-based split would shift every index after the new item,
        running some tests twice and others nowhere with every job green.
        """
        items = _suite()
        before = {item.nodeid: i for i, shard in enumerate(_shards(items, 6)) for item in shard}
        grown = items[:100] + [_Item("tests/test_new.py::test_only_here")] + items[100:]
        after = {item.nodeid: i for i, shard in enumerate(_shards(grown, 6)) for item in shard}
        assert {k: v for k, v in after.items() if k in before} == before
        assert "tests/test_new.py::test_only_here" in after

    def test_the_dropped_items_are_reported_as_deselected(self):
        """What a shard leaves out is reported to pytest, once, and is the rest.

        With two shards over 240 items, shard 0 keeps some and deselects the
        others; kept plus reported must be the whole 240 with no overlap.
        """
        items = _suite()
        config = _Config()
        kept = list(items)
        apply_shard(config, kept, "0/2")
        assert len(config.hook.calls) == 1
        dropped = config.hook.calls[0]
        assert len(kept) + len(dropped) == 240
        assert not {i.nodeid for i in kept} & {i.nodeid for i in dropped}

    def test_unset_deselects_nothing_and_reports_nothing(self):
        """No ``SHEKEL_TEST_SHARD`` -- every local run -- is the whole suite."""
        items = _suite()
        config = _Config()
        kept = list(items)
        apply_shard(config, kept, None)
        assert kept == items
        assert not config.hook.calls


class TestEveryProcessComputesTheSameSplit:
    """Claim 2: the assignment is a pure function of the node id, in any process."""

    @pytest.mark.parametrize(("key", "expected"), [
        ("tests/test_routes/test_grid.py::TestGrid::test_renders", 5),
        ("tests/test_config.py::test_a", 2),
        # Cross-checked: printf '%s' KEY | sha256sum -> 866a7d8dd8bd5c12...
        # int(0x866a7d8dd8bd5c12) % 6 == 4.
        ("tests/test_config.py::test_b", 4),
        ("tests/test_config.py::test_c", 5),
        ("tests/test_routes/test_auth.py::TestLogin::test_ok", 4),
        # Cross-checked: sha256sum -> 26802c60686898a3...; % 6 == 1.
        ("tests/test_arch/test_the_shards_partition_the_suite.py::test_x", 1),
        ("tests/test_utils/test_dates.py::TestAddMonths::test_leap[2028-02-29]", 1),
        ("tests/test_models/test_x.py::test_y", 2),
    ])
    def test_the_shard_of_a_key_is_pinned(self, key, expected):
        """Eight keys pinned to their SHA-256 shard of six.

        A salted ``hash()`` would match all eight with probability (1/6)^8,
        so swapping one in fails here rather than splitting CI six ways.
        """
        assert shard_of(key, 6) == expected


class TestAMalformedShardIsRefused:
    """A job that asked for a share must get that share or stop."""

    @pytest.mark.parametrize(("spec", "expected"), [
        ("0/6", (0, 6)),
        ("5/6", (5, 6)),
        ("0/1", (0, 1)),
    ])
    def test_a_well_formed_spec_is_read(self, spec, expected):
        """``<index>/<total>`` reads as ``(index, total)``."""
        assert parse_shard(spec) == expected

    @pytest.mark.parametrize(
        "spec", ["6/6", "7/6", "1/0", "0/0", "-1/6", "a/6", "1", "", "1/6/2", " 1/6"],
    )
    def test_a_malformed_spec_is_a_usage_error(self, spec):
        """Out of range, non-numeric or mis-shaped: refused, never "run all"."""
        with pytest.raises(pytest.UsageError, match=SHARD_ENV):
            parse_shard(spec)


def _workflow(name):
    """Parse one workflow file."""
    return yaml.safe_load((_WORKFLOWS / name).read_text(encoding="utf-8"))


def _run_bare(line):
    """What follows ``pytest`` in a shell ``line`` that invokes it, or None for one that does
    not.
    """
    found = re.search(r"(?:^|[\s;&|(])(?:python3? -m )?pytest\b(.*)", line)
    return found and found[1]


def _spares_the_suite(arguments):
    """Whether pytest, given ``arguments``, runs nothing of the app's suite (ruling#5170).

    It must name what it runs, since ``pytest.ini`` answers a bare run with the
    suite, and name it before any option, whose value could be taken for it.
    Each path named must exist and neither lie in ``tests/`` nor hold it, so what
    this cannot read as one is refused: a glob, a node id, a variable, or a
    second command on the line.
    """
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("paths", nargs="*")
    for option in "ckmnopW":  # pytest's short options that take a value, which is no path
        parser.add_argument(f"-{option}", action="append")
    words = shlex.split(arguments)
    named = parser.parse_known_intermixed_args(words)[0].paths
    paths = [(REPO_ROOT / path).resolve() for path in named]
    return bool(named) and words[0] == named[0] and all(
        path.exists() and not path.is_relative_to(_SUITE) and not _SUITE.is_relative_to(path)
        for path in paths
    )


class TestCIHandsEveryShardItsOwnShare:
    """The wiring in ``ci.yml`` and ``calendar-sweep.yml`` the partition claims depend on."""

    def test_each_shard_job_is_given_its_own_index_of_the_total(self):
        """``SHEKEL_TEST_SHARD`` is the job's index of the matrix's size.

        A constant here would make every job run the SAME share -- one twelfth
        of the suite, twelve times, all green -- so the value must come from the
        job's own position.  ``fail-fast`` is off so one red shard cannot
        cancel the rest of the report.
        """
        job = _workflow("ci.yml")["jobs"]["test"]
        run = next(step for step in job["steps"] if step["name"] == "Run tests")
        assert run["env"] == {
            SHARD_ENV: "${{ strategy.job-index }}/${{ strategy.job-total }}",
        }
        assert job["strategy"]["fail-fast"] is False
        assert len(job["strategy"]["matrix"]["shard"]) == 12

    def test_each_date_of_the_sweep_runs_every_shard_once(self):
        """Each sweep job runs its own shard of its date, and each date every shard.

        The sweep runs each date as shards (ruling#5708), in a matrix of dates and
        shards whose ``strategy.job-index`` counts every job, so its suite step
        names its shard from the matrix, of the count after the slash.  A list
        shorter than that count leaves a share of every date unrun, each job
        green; a constant runs one share at every index.  ``fail-fast`` is off so
        one red date or shard cannot cancel the rest.
        """
        job = _workflow("calendar-sweep.yml")["jobs"]["sweep"]
        suite = [step for step in job["steps"]
                 if step.get("run", "").startswith("./scripts/test.sh ")]
        assert len(suite) == 1
        index, slash, total = suite[0]["env"][SHARD_ENV].partition("/")
        assert (index, slash) == ("${{ matrix.shard }}", "/")
        assert job["strategy"]["matrix"]["shard"] == list(range(int(total)))
        assert SHARD_ENV not in job.get("env", {})
        assert job["strategy"]["fail-fast"] is False

    def test_the_container_tests_run_in_ci(self):
        """``-m ""`` overrides the wrapper's local ``not docker`` default.

        Without it the 28 ``tests/test_deploy`` container tests would be
        DESELECTED in CI -- no line in any report -- where they are the only
        place they run.
        """
        job = _workflow("ci.yml")["jobs"]["test"]
        run = next(step for step in job["steps"] if step["name"] == "Run tests")["run"]
        assert run.startswith("./scripts/test.sh ")
        # The LAST ``-m`` wins in pytest, so it must be the empty one.
        assert re.findall(r'-m (""|\S+|"[^"]*")', run)[-1] == '""'


    @pytest.mark.parametrize("workflow", ["ci.yml", "calendar-sweep.yml"])
    def test_no_workflow_brings_its_own_cluster(self, workflow):
        """Every suite run in CI goes through ``scripts/test.sh``'s one cluster.

        A ``services:`` block is a second cluster configuration -- ci.yml's ran
        with ``lock_timeout`` off, the sweep's with durability on -- and ruling
        R-BI40 retired both.  So no line may invoke pytest itself on the app
        suite (:func:`_spares_the_suite`), and some step must run the suite
        through the wrapper.
        """
        through_wrapper = 0
        for name, job in _workflow(workflow)["jobs"].items():
            assert "services" not in job, f"{workflow}: job {name!r} brings its own cluster"
            for step in job["steps"]:
                for line in step.get("run", "").replace("\\\n", " ").splitlines():
                    bare = _run_bare(line)
                    assert bare is None or _spares_the_suite(bare), (
                        f"{workflow}: {step['name']!r} runs {line.strip()!r}"
                    )
                    through_wrapper += line.lstrip().startswith("./scripts/test.sh ")
        assert through_wrapper, f"{workflow} never runs the suite through scripts/test.sh"

    @pytest.mark.parametrize("line", [
        "pytest tools/quill -c /dev/null -q",
        'pytest tools/rehearsal -c /dev/null -q -m "not cluster"',
        "python -m pytest forge/updates -c /dev/null",
        "pytest tools/quill forge/ci-inputs --tb=short",
    ])
    def test_a_line_that_names_only_what_lies_outside_the_suite_may_run(self, line):
        """Any folder but the suite's own, with no list of them to keep."""
        assert _spares_the_suite(_run_bare(line))

    @pytest.mark.parametrize("line", [
        "pytest",
        "pytest -c /dev/null -q",
        "pytest -k tools",
        "pytest --confcutdir tools",
        "pytest .",
        "pytest tests/",
        "pytest ./tests/test_arch",
        "pytest tools/../tests",
        "python -m pytest tests/test_forge",
        "pytest tools/quill tests/ -q",
        "pytest tests/ --ignore=tools/quill",
        "pytest forge/ci-inputs tests/test_models",
        "pytest tools/quill tests/test_config.py::test_a",
        "pytest tools/quill tests/test_*.py",
        "pytest tools/quill && pytest tests/",
        'pytest "${GITHUB_WORKSPACE}/tests"',
    ])
    def test_a_line_that_could_run_the_suite_is_refused(self, line):
        """The suite named, held in what is named, or run because nothing is named."""
        assert not _spares_the_suite(_run_bare(line))
