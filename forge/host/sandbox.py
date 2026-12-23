"""Where homelab-apply runs what it does not trust: a throwaway account, in a systemd unit of its
own.

The commit's code runs with no network (``build.py``), and ``curl``, given an address and nothing
else of the commit's, with it (``downloads.py``).
"""

from collections.abc import Callable

# How long a command may run before systemd stops it.
LIMIT = "10min"

# How a command is run: its command line, its environment and whether it has the network in, the
# command line to run out.
Sandbox = Callable[[list[str], dict[str, str], bool], list[str]]


def systemd_run(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
    """The command line that runs ``command``, with ``environment``, as a throwaway account
    (``DynamicUser=``) with no home folders, stopped after LIMIT, and with no network unless
    ``network``."""
    return ["/usr/bin/systemd-run", "--quiet", "--wait", "--pipe", "--collect",
            "--service-type=exec", "--property=DynamicUser=yes",
            f"--property=PrivateNetwork={'no' if network else 'yes'}",
            "--property=ProtectHome=yes", f"--property=RuntimeMaxSec={LIMIT}",
            *(f"--setenv={key}={value}" for key, value in environment.items()), *command]
