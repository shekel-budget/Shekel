"""The operations scripts' swept readers keep their meaning without a pipe.

Plan step **balance:X-dm**, rulings **R-BAL252** (sweep every early-exiting
reader under ``pipefail``) and **R-BAL254** (the running-check has ONE home).
``deploy/shekel-deploy.sh``'s migration check read a listed revision as
absent because ``grep -q`` left its pipe while ``printf`` was still writing
(finding BAL-618).  The same shape sat in the scripts graded here, none with
a test until now:

* ``scripts/_container_lib.sh``'s ``container_running``, the shell scripts'
  one home of "is this container running?", sourced by
  ``scripts/_backup_lib.sh`` and by the deploy script (whose own module
  grades its side);
* ``scripts/restore.sh``'s ``start_app``, whose wait for the app container
  asks it through that same check;
* ``scripts/reconcile_prod_to_canonical.sh``'s ``extract_env_value``.

The reconcile's ``.env`` is graded here too, by its text: it holds every
variable the compose files it copies in require (plan#4390, when the pin
became ``SHEKEL_IMAGE``).

The restore script is graded further here, for task plan#3609 (ruling
plan#3534): it hands the restored database to the owner login with the
database container's provisioning script, and starts the app the way docker
compose made it, read from the app container's own labels, so the deploy
runs before the app serves; its exit trap says where a failure left the
restore.  And for task plan#3677 (ruling plan#3675): it takes a pre-deploy
dump too, validated before anything is changed and restored in one
transaction that drops the app's schemas first.  What that transaction does
to a real database, a table the dump lacks and a dump cut short, is graded
in ``tests/test_deploy/test_provision_roles.py``, which starts a cluster.
And for task plan#4713 (finding plan#4251): it refuses a safety dump
directory it cannot write by name, before it asks to confirm.

**Neither the reconcile script nor the restore script is run here.**  One
writes production's ``/opt/docker/shekel`` (a hardcoded ``PROD_ROOT``), the
other drops a database, so each test reads functions' text out of its script
and runs that, against a temporary tree or a stub ``docker``.  The restore's
whole sequence is graded the same way: its configuration block, every
function and its exit trap, read from its text, run ``main`` with probe
container names, and a stubbed run's ``DOCKER_HOST`` names a socket that
does not exist, so a ``docker`` that is not the stub reaches no daemon.  The
expected values are worked by hand from what the old spellings printed.  The
reconcile's pipeline keeps grep, now ending in a reader that drains, and
carries ``|| true``, so its race only ever cost a status nobody read: these
tests grade the meaning, not a race.
"""
