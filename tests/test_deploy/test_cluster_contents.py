"""What the deploy compares two PostgreSQL clusters by (``cluster_contents``,
``deploy/_shekel_deploy_major.sh``), read from real servers: a move to another major deletes the
old one's files once the new one prints the same (ruling#5623), so whatever this read cannot see
is lost in silence.

One cluster holds rows of each kind of value the app stores, and a second, made as the move makes
one, holds them by a dump and a load.  Each test changes the second one way and names the lines
that then differ, or that none does.  The two are of one major, the image ``docker-compose.yml``
pins; what the move does around the read is ``test_shekel_deploy_behaviour/test_the_major_move``'s,
against a stub ``docker``.

``docker``-marked, as ``test_provision_roles`` is, whose clusters these are.
"""
from __future__ import annotations

import subprocess
from collections.abc import Iterator

import pytest

from tests._repo_root import REPO_ROOT

from .test_provision_roles import (
    _APP_SHAPED_SCHEMA, _DATABASE, _SUPERUSER, _Cluster, _password, _started, _take_dump,
)

pytestmark = pytest.mark.docker

#: How long one read of a cluster this small may take.
_READ_TIMEOUT_S = 30
#: Rows of each kind of value whose text a server's settings decide, and the ones the app's money
#: and history are kept in; a name that needs quoting, two rows alike, and an empty table.
_ROWS = """
INSERT INTO public.alembic_version VALUES ('a');
INSERT INTO budget.accounts (name) VALUES ('Checking'), ('Savings');
INSERT INTO budget.entries (account_id, amount) VALUES (1, 565.37), (1, 565.36), (2, NULL);
CREATE TABLE budget.kinds (id integer, at timestamptz, day date, held interval, raw bytea,
                           ratio double precision, detail jsonb, note text);
INSERT INTO budget.kinds VALUES
    (1, '2026-12-22 23:30:00-05', '2026-12-22', '1 day 02:03:04', '\\x00ff', 0.30000000000000004,
     '{"b": 1, "a": null}', ''),
    (2, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
CREATE TABLE budget."Odd name" ("select" text);
INSERT INTO budget."Odd name" VALUES ('same'), ('same');
CREATE TABLE budget.empty (id integer);
"""
#: The read, as the deploy makes it: its functions sourced, its settings the service's.
_READ = """
set -euo pipefail
source "$1/scripts/_container_lib.sh"
source "$1/deploy/_shekel_deploy_major.sh"
DB_USER="$2" DB_NAME="$3"
cluster_contents "$4"
"""


def _contents(cluster: _Cluster) -> list[str]:
    """What the deploy's read prints of ``cluster``, a line each.

    Raises:
        AssertionError: when the read fails, with its error.
    """
    done = subprocess.run(
        ["bash", "-c", _READ, "_", str(REPO_ROOT), _SUPERUSER, _DATABASE, cluster.container],
        capture_output=True, text=True, timeout=_READ_TIMEOUT_S, check=False)
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()


@pytest.fixture(name="clusters", scope="module")
def _clusters(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[_Cluster, _Cluster]]:
    """The cluster that holds the rows, and the one its dump was loaded into as the move loads
    it: in one transaction, on a first boot that made the logins, which it is then handed to."""
    folder = tmp_path_factory.mktemp("contents")
    logins = {"OWNER_ROLE_PASSWORD": _password(), "APP_ROLE_PASSWORD": _password()}
    (folder / "old").mkdir()
    (folder / "new").mkdir()
    with _started(folder / "old", **logins) as old, _started(folder / "new", **logins) as new:
        old.superuser(_APP_SHAPED_SCHEMA + _ROWS)
        dump = folder / "dumps" / "moved.dump"
        _take_dump(old, dump)
        with dump.open("rb") as archive:
            loaded = subprocess.run(
                ["docker", "exec", "-i", new.container, "pg_restore", "-U", _SUPERUSER, "-d",
                 _DATABASE, "--single-transaction"], stdin=archive, capture_output=True,
                text=True, timeout=_READ_TIMEOUT_S, check=False)
        assert loaded.returncode == 0, loaded.stderr
        handed = new.provision()
        assert handed.returncode == 0, handed.stderr
        yield old, new


def _differing(clusters: tuple[_Cluster, _Cluster], change: str, undo: str) -> set[str]:
    """Run ``change`` in the second cluster, read both, and run ``undo``.

    Args:
        clusters: The two.
        change: The SQL that makes them differ, or does not.
        undo: The SQL that takes it back, so each test finds the two alike.

    Returns:
        The first three words of each line only one of them printed: where it is, what it is, its
        name.
    """
    old, new = clusters
    new.superuser(change)
    try:
        only_one = set(_contents(old)) ^ set(_contents(new))
    finally:
        new.superuser(undo)
    return {" ".join(line.split(" ")[:3]) for line in only_one}


def test_a_dump_loaded_into_another_cluster_reads_the_same(clusters):
    """Line for line, and what is read is each table, its rows counted, and each sequence."""
    old, new = clusters
    read = _contents(old)
    assert _contents(new) == read
    counted = [" ".join(line.split(" ")[:-1]) for line in read if ": table " in line]
    assert counted == [
        'shekel: table budget."Odd name" 2 rows', "shekel: table budget.accounts 2 rows",
        "shekel: table budget.empty 0 rows", "shekel: table budget.entries 3 rows",
        "shekel: table budget.kinds 2 rows", "shekel: table public.alembic_version 1 rows",
        "shekel: table system.audit_log 3 rows",
    ]
    assert [line for line in read if ": sequence " in line] == [
        "shekel: sequence budget.accounts_id_seq 2 true",
        "shekel: sequence budget.entries_id_seq 3 true",
        "shekel: sequence system.audit_log_id_seq 3 true",
    ]
    assert [line for line in read if line.startswith("role ")] == [
        "role shekel_app", "role shekel_owner", f"role {_SUPERUSER}"]


@pytest.mark.parametrize(("change", "undo", "differs"), [
    ("UPDATE budget.entries SET amount = 565.37 WHERE id = 2",
     "UPDATE budget.entries SET amount = 565.36 WHERE id = 2", {"shekel: table budget.entries"}),
    ("UPDATE budget.kinds SET note = NULL WHERE id = 1",
     "UPDATE budget.kinds SET note = '' WHERE id = 1", {"shekel: table budget.kinds"}),
    ("UPDATE budget.kinds SET ratio = 0.3 WHERE id = 1",
     "UPDATE budget.kinds SET ratio = 0.30000000000000004 WHERE id = 1",
     {"shekel: table budget.kinds"}),
    ("INSERT INTO budget.empty VALUES (1)", "TRUNCATE budget.empty",
     {"shekel: table budget.empty"}),
    ("""UPDATE budget."Odd name" SET "select" = 'other'""",
     """UPDATE budget."Odd name" SET "select" = 'same'""", {'shekel: table budget."Odd'}),
    ("SELECT nextval('budget.accounts_id_seq')", "SELECT setval('budget.accounts_id_seq', 2)",
     {"shekel: sequence budget.accounts_id_seq"}),
    ("SELECT setval('budget.accounts_id_seq', 2, false)",
     "SELECT setval('budget.accounts_id_seq', 2)", {"shekel: sequence budget.accounts_id_seq"}),
    ("ALTER TABLE budget.empty RENAME TO gone", "ALTER TABLE budget.gone RENAME TO empty",
     {"shekel: table budget.empty", "shekel: table budget.gone"}),
    ("CREATE ROLE made_by_hand", "DROP ROLE made_by_hand", {"role made_by_hand"}),
    (f"ALTER DATABASE {_DATABASE} SET TimeZone TO 'America/New_York'",
     f"ALTER DATABASE {_DATABASE} RESET ALL", {f"setting on {_DATABASE}:"}),
    ("ALTER ROLE ALL SET work_mem TO '5MB'", "ALTER ROLE ALL RESET ALL", {"setting on every"}),
    ("CREATE DATABASE other ENCODING 'SQL_ASCII' LOCALE 'C' TEMPLATE template0",
     "DROP DATABASE other", {"database other SQL_ASCII"}),
], ids=["a-cent", "null-for-empty", "a-last-digit", "a-row-more", "a-quoted-name",
        "a-sequence", "a-sequence-not-called", "a-table-renamed", "a-role", "a-database-setting",
        "a-setting-for-all", "a-database"])
def test_each_difference_is_seen(clusters, change, undo, differs):
    """One change in the new cluster, and exactly its own lines differ."""
    assert _differing(clusters, change, undo) == differs


@pytest.mark.parametrize(("change", "undo"), [
    ("UPDATE budget.entries SET amount = amount WHERE id = 1", "SELECT 1"),
    ("""ALTER SYSTEM SET TimeZone TO 'Asia/Tokyo'; ALTER SYSTEM SET DateStyle TO 'SQL, DMY';
        ALTER SYSTEM SET IntervalStyle TO 'iso_8601'; ALTER SYSTEM SET bytea_output TO 'escape';
        ALTER SYSTEM SET extra_float_digits TO 0; SELECT pg_reload_conf(), pg_sleep(0.5)""",
     "ALTER SYSTEM RESET ALL; SELECT pg_reload_conf(), pg_sleep(0.5)"),
    ("ALTER ROLE shekel_app SET search_path TO budget", "ALTER ROLE shekel_app RESET ALL"),
], ids=["the-order-rows-are-stored-in", "the-servers-own-settings", "a-logins-own-setting"])
def test_what_is_no_difference_is_not_one(clusters, change, undo):
    """The rows' order and each server's settings change no row; a login's is
    ``provision_roles.sh``'s to state."""
    assert _differing(clusters, change, undo) == set()
