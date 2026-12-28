"""The side probe's boot (step X-cx's K1b-2): a side's app started as production's gunicorn
starts it, the ``app`` of its tree's own ``run.py`` (the ``Dockerfile``'s ``run:app``), on a
copy, under the pinned instant, and one query answered, so a rollback is known to come up on
what the release left (the K1b plan's item 1).

Run BY PATH under the side's venv, with the side's worktree as its directory, in the
environment :func:`tools.rehearsal.sides.side_environment` builds::

    <side venv>/bin/python <kit>/tools/rehearsal/side/boot.py <ISO 8601 instant>

THE APP IS THE SIDE'S.  Python made ``sys.path[0]`` this file's directory, which is the KIT's;
it becomes the worktree, as gunicorn puts its own directory first, before ``run.py`` runs.
The clock is frozen as ``side/deploy.py`` freezes it (that module says what the pin reaches),
before it runs, so the app's import-time code reads it too.  The session is the one the app
holds (Flask-SQLAlchemy's own key for it), so this file imports nothing of ``app``.  It exits
0 once the query has answered; a boot or a query that fails ends it non-zero, with its
traceback.
"""
import datetime
import os
import runpy
import sys

import sqlalchemy
import time_machine

#: What gunicorn is started on, in the side's worktree.
_ENTRY = "run.py"
#: The query the boot proves its session with (the hand kit's, ``g1nomig.py``).
_QUERY = sqlalchemy.text("SELECT count(*) FROM salary.pay_stubs")


def main() -> None:
    """Freeze the clock at ``sys.argv[1]``, boot the side's app by its ``run.py``, query once."""
    sys.path[0] = os.getcwd()
    with time_machine.travel(datetime.datetime.fromisoformat(sys.argv[1]), tick=False):
        flask_app = runpy.run_path(_ENTRY)["app"]
        with flask_app.app_context():
            flask_app.extensions["sqlalchemy"].session.execute(_QUERY).scalar_one()


if __name__ == "__main__":
    main()
