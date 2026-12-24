"""Write every figure of one database to a file, read with this tree's own ``app``.

Usage, from this tree's root, on a private copy: it signs in as each owner and opens the grid,
which adds the paychecks a rolling schedule lacks (:func:`tests.figures.owners.signed_in_owner`)::

    DATABASE_URL=postgresql://... python tests/figures/read.py OUT.json [[--but] FAMILY ...]

``OUT.json`` holds one JSON object, a line a figure, by name.  It is written once every family
has been read, so there is never a part of one.  Families named after it are read alone, or,
after ``--but``, every family but those: none rests on another, so several of these can share
the work, each on a copy of its own.  Two that name the same families, one of them after
``--but``, read every family this tree has, whether or not their caller knows of it.

Exit status: 0 written; 1 asked for in words it does not take; 2 nothing measured, whatever was
raised, its traceback printed.
"""

import sys
from collections import Counter
from pathlib import Path

# Python puts this file's own directory first on ``sys.path``, so the tree's root is put
# there: the ``app`` read is then this tree's.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# Pylint: ``wrong-import-position`` -- the imports below resolve only after the line above,
# and the exit status is armed before the rest so an import that fails ends the run as 2 too.
# pylint: disable=wrong-import-position
from tools.ci.exit_status import arm  # noqa: E402

arm(__name__)

from tests.figures.families import FAMILIES, read_figures  # noqa: E402
from tests.figures.names import family_of, reading_text  # noqa: E402
from app import create_app  # noqa: E402
from app.extensions import login_manager  # noqa: E402
from app.rate_limits import limiter  # noqa: E402
# pylint: enable=wrong-import-position

_USAGE = (
    "usage: read.py OUT.json [[--but] FAMILY ...] (DATABASE_URL names the database)\n"
    f"the families: {' '.join(FAMILIES)}"
)


def main(written: Path, words: "list[str]") -> None:
    """Read the families *words* names, write *written*, then print how many each gave."""
    app = create_app()
    # Strong protection refuses a session no sign-in made (``tests/manual/forged_sign_in.py``).
    login_manager.session_protection = None
    # Production's limits are for one browser's clicks, and this environment has no store to
    # count them in, where production's settings refuse every page with a 500 before it is
    # drawn: two versions so refused read alike (task#2773's first run, 259 of 259 pages).
    limiter.enabled = False
    figures = read_figures(app, {word: FAMILIES[word] for word in words})
    written.write_text(reading_text(figures), encoding="utf-8")
    for word, count in Counter(map(family_of, figures)).items():
        print(f"{word}: {count}")


def _asked_for(words: "list[str]") -> "list[str]":
    """Return the families *words* ask for: those named, all but those after ``--but``, or all.

    Raises:
        SystemExit: A word is no family, or none is left to read.
    """
    but = words[:1] == ["--but"]
    named = set(words[1:] if but else words)
    asked = [word for word in FAMILIES if (word in named) != but] if words else list(FAMILIES)
    if not asked or not FAMILIES.keys() >= named:
        raise SystemExit(_USAGE)
    return asked


if __name__ == "__main__":
    if len(sys.argv) == 1:
        raise SystemExit(_USAGE)
    main(Path(sys.argv[1]), _asked_for(sys.argv[2:]))
