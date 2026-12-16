"""The cluster this suite runs on keeps its data in memory (plan#4640, ruling plan#4660).

``scripts/private_cluster.py`` starts every run's cluster with its data directory on a tmpfs
of the container's own, so the hundreds of gigabytes of pages a run dirties never reach a
disk.  The stub-driven cases (``test_private_cluster.py``) grade the ``docker run`` that asks
for it; this asks the cluster itself, which only a real run can answer.
"""
from tests._worker_database import _ADMIN_CONNECTION


def test_the_suite_s_cluster_keeps_its_data_directory_in_memory():
    """The cluster's data directory, WAL included, is a tmpfs mount: the server's own
    ``data_directory`` is a mount point in its ``/proc/self/mounts``, of type ``tmpfs``.
    Read on the worker's admin connection, as the image's superuser, so ``pg_read_file``
    may read it."""
    with _ADMIN_CONNECTION.cursor() as cur:
        cur.execute(
            "SELECT current_setting('data_directory'), pg_read_file('/proc/self/mounts')"
        )
        data_directory, mounts = cur.fetchone()
    mounted = {fields[1]: fields[2] for fields in (line.split() for line in mounts.splitlines())}
    kind = mounted.get(data_directory)
    assert kind == "tmpfs", (
        f"the cluster's data directory {data_directory} is "
        f"{f'a {kind} mount' if kind else 'no mount of its own'}, not a tmpfs, so every page "
        "the suite writes reaches a disk (scripts/private_cluster.py, _PGDATA)"
    )
