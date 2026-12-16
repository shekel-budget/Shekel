"""The container the test-db image is baked in: how it is started, and what it runs.

:mod:`scripts.build_test_db_image` starts it, builds the template in its cluster, shuts the
cluster down and commits the container; HOW it runs is this module's.  Split out of that
script by plan#4640, which took it past pylint's 1000 lines.

Its cluster runs as every throwaway test cluster does (ruling plan#4660): in memory and
non-durable, by the same mount and settings :mod:`scripts.private_cluster` gives a run's.  A
tmpfs goes with its container, and ``docker commit`` would not capture one anyway, so the
container itself copies the stopped cluster to where the image keeps it (:data:`_SCRIPT`).

Imported only by a bake, never at the image script's top: its ``--print-tag`` imports nothing
beyond the standard library.
"""
from __future__ import annotations

import os

from scripts import private_cluster

# What the container runs, its arguments postgres's ``-c`` settings.  The image's entrypoint
# makes the cluster and runs postgres; the copy runs only once postgres has exited 0.  So the
# container's exit status is 0 only when postgres did not crash AND its cluster was copied
# whole, which is what the builder waits for before it commits.  It does NOT say the shutdown
# was clean: an immediate stop exits 0 too (measured 2026-12-16; a killed postgres, 137).
# What proves that is the verification, which refuses an image that starts in crash recovery.
_SCRIPT = ('docker-entrypoint.sh postgres "$@" '
           f"&& cp -a {private_cluster.PGDATA} {private_cluster.BAKED_PGDATA}")

# THE BAKE CONTAINER IS THE LAST PUBLISHED PORT IN THIS HARNESS, and the
# number it publishes on is CHOSEN rather than assigned.  `docker run -p
# 127.0.0.1::5432` lets dockerd pick, and on a rootless daemon that is a
# 25-40% failure: dockerd's portallocator picks inside the container's network
# namespace and rootlesskit then binds the same number on the HOST, where a
# different set of sockets lives.  `net.ipv4.ip_local_port_range` is
# 32768-60999, byte-identical to docker's publish band, and this host routinely
# holds thousands of sockets in it.  Measured 2026-09-05, rootless daemon:
#
#     12 containers, docker-assigned, removed between each     5/12 failed
#     12 containers, docker-assigned, none removed             3/12 failed
#     12 containers, caller-chosen port outside the band       0/12 failed
#      8 containers, docker-assigned, on the ROOT daemon       0/8  failed
#
# The third row is the fix and the second is why it is a diagnosis rather than
# a guess: with nothing recycled there is no release race left to blame.  The
# run container solved this by having no port at all (`scripts/test.sh`); this
# one cannot, because the postgres entrypoint's post-`initdb` `psql` hardcodes
# `/var/run/postgresql` and `PGHOST` does not override it (measured: exit 2
# either way), and mounting over that path leaves files this user cannot
# delete.  So it keeps a port and picks a safe one.
#
# 20000-32767 is entirely BELOW the ephemeral range, so nothing allocates into
# it behind our back.  The number is derived from the PID for the same reason
# the container NAME is: two worktrees on one branch derive the same cache key
# and so bake at the same moment, and a single fixed port would make the second
# one fail.  A PID is also what makes the ordinary advice work -- a re-run is a
# new PID and therefore a different port -- which is why this is not wrapped in
# a retry loop.
PORT_BAND = range(20000, 32768)


def host_port() -> int:
    """Return this process's host port for the bake container.

    Returns:
        A port in :data:`PORT_BAND`, derived from the PID so two concurrent
        bakes do not collide and a re-run lands somewhere else.
    """
    return PORT_BAND[os.getpid() % len(PORT_BAND)]


def run_arguments(image: str, port: int) -> list[str]:
    """Return what follows ``docker run -d --name NAME`` to start the bake container.

    Its cluster is made with the superuser every start of the image then has
    (:data:`scripts.private_cluster.USER`).

    Args:
        image: The base image the cluster is made from.
        port: The host port its postgres is published on (:func:`host_port`).

    Returns:
        The arguments, the image and what it runs last.
    """
    return [
        "-e", f"POSTGRES_USER={private_cluster.USER}",
        "-e", f"POSTGRES_PASSWORD={private_cluster.PASSWORD}",
        "-e", "POSTGRES_DB=postgres", *private_cluster.DATA_IN_MEMORY,
        "-p", f"127.0.0.1:{port}:5432", image,
        # The entrypoint execs any command but postgres as it is given.
        "sh", "-c", _SCRIPT, "sh",
        *(arg for setting in private_cluster.NON_DURABLE for arg in ("-c", setting)),
    ]
