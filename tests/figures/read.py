"""Write every figure of one database to a file, read with this tree's own ``app``.

Usage, from this tree's root, on a private copy: it signs in as each owner and opens the grid,
which adds the paychecks a rolling schedule lacks (:func:`tests.figures.owners.signed_in_owner`)::

    DATABASE_URL=postgresql://... python tests/figures/read.py OUT.json [FAMILY ...]

``OUT.json`` holds one JSON object, a line a figure, by name.  It is written once every family
has been read, so there is never a part of one.  Families named after it are read alone: none
rests on another, so several of these can share the work, each on a copy of its own.

Exit status: 0 written; 2 nothing measured, whatever was raised, its traceback printed.
"""

import json
import sys
from collections import Counter
from pathlib import Path

# Python puts this file's own directory first on ``sys.path``, so the tree's root is put
# there: the ``app`` read is then this tree's.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# Pylint: ``wrong-import-position`` -- the imports below resolve only after the line above,
# and the exit status is armed before the rest so an import that fails ends the run as 2 too.
# pylint: disable=wrong-import-position
from tests.manual.exit_status import arm  # noqa: E402

arm(__name__)

from tests.figures.families import FAMILIES, read_figures  # noqa: E402
from app import create_app  # noqa: E402
from app.extensions import login_manager  # noqa: E402
from app.rate_limits import limiter  # noqa: E402
# pylint: enable=wrong-import-position


def main(written: Path, words: "list[str]") -> None:
    """Read the families *words* names, write *written*, then print how many each gave."""
    app = create_app()
    # Strong protection refuses a session no sign-in made (``tests/manual/forged_sign_in.py``).
    login_manager.session_protection = None
    # Production's limits are for one browser's clicks, and this environment has no store to
    # count them in (``tests/manual/verify_render_surfaces.py``).
    limiter.enabled = False
    figures = read_figures(app, {word: FAMILIES[word] for word in words})
    written.write_text(
        json.dumps(figures, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8",
    )
    for word, count in Counter(name.partition("/")[0] for name in figures).items():
        print(f"{word}: {count}")


if __name__ == "__main__":
    _, *asked = sys.argv
    if not asked or not FAMILIES.keys() >= set(asked[1:]):
        raise SystemExit(
            "usage: read.py OUT.json [FAMILY ...] (DATABASE_URL names the database)\n"
            f"the families: {' '.join(FAMILIES)}"
        )
    main(Path(asked[0]), asked[1:] or list(FAMILIES))
