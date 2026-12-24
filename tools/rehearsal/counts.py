"""The counts (task#6261): the questions later steps rest on, asked of the deployed copy.

``tests/figures/counts/*.sql`` say how many of each shape of record there are, which steps that
move the records to other tables are planned on.  They are asked of base's copy AFTER its deploy,
from base's tree, since a dump can be older than the tables they name.  What they answer is
production's own, so it goes into ``--out`` alone.
"""
from __future__ import annotations

from pathlib import Path

from tools.rehearsal import bench, readings

_COUNTS = readings.FIGURES / "counts"


def count(made: bench.Bench, state: bench.State, out: Path) -> int:
    """Ask each question of ``state``'s tree of its copy; how many there were.  Each answer is
    ``counts_<question>.txt`` in ``out``.

    Raises:
        bench.BenchError: when the tree asks none, or one could not be answered
            (:meth:`bench.Bench.ask`).
    """
    questions = sorted((state.worktree / _COUNTS).glob("*.sql"))
    if not questions:
        raise bench.BenchError(f"{state.name} ({state.commit}) holds no question in {_COUNTS}, "
                               "so nothing later steps rest on was counted")
    for question in questions:
        made.ask(state.database, question, out / f"counts_{question.stem}.txt")
    return len(questions)
