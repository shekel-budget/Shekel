"""What the builder says of the forge and of CI's machines, held to the files that decide it.

The builder is installed by production's package, from ``main``, and what it names here is
installed by others.  Each name below is spelled in two places that cannot share one: a wrong one
would have every build refused, or the machine run outside CI's limits.
"""

import configparser
import re
import subprocess
from pathlib import Path, PurePosixPath

import yaml

from shekel_build import CONSOLES, GITEA, Commands

FORGE = Path(__file__).resolve().parents[1]
UNIT = (FORGE / "app-image" / "shekel-build.service").read_text(encoding="utf-8")


def _unit(key: str) -> list[str]:
    """Each value the unit gives ``key``, in order."""
    return re.findall(rf"^{key}=(.*)$", UNIT, re.MULTILINE)


def _set_in(script: str) -> dict[str, str]:
    """Each constant the script ``forge/ci-runner/SCRIPT`` sets, as it is written there."""
    text = (FORGE / "ci-runner" / script).read_text(encoding="utf-8")
    return dict(re.findall(r"^readonly ([A-Z_]+)=(\S+)$", text, re.MULTILINE))


def test_main_is_read_where_gitea_keeps_it_as_the_account_gitea_runs_as() -> None:
    """The folder on this host is where Gitea's compose file mounts the folder its settings keep
    repositories in, each at ``OWNER/NAME.git`` in lower case; and the account is the container's,
    whose group has the same number."""
    compose = yaml.safe_load((FORGE / "gitea" / "docker-compose.yml").read_text(encoding="utf-8"))
    gitea = compose["services"]["gitea"]
    settings = configparser.ConfigParser(interpolation=None)
    # Gitea's file begins with settings of no section, which Python's reader needs one for.
    settings.read_string("[DEFAULT]\n" + (FORGE / "gitea" / "config" / "app.ini").read_text(
        encoding="utf-8"))
    kept = PurePosixPath(settings["repository"]["ROOT"])
    mounts = {PurePosixPath(inside): PurePosixPath(here) for here, inside, *_ in (
        volume.split(":") for volume in gitea["volumes"])}
    below, = (inside for inside in mounts if kept.is_relative_to(inside))
    folder = mounts[below] / kept.relative_to(below)
    assert GITEA.url == f"{folder}/shekel-budget/shekel.git"
    assert gitea["user"] == f"{GITEA.account}:{GITEA.account}"


def test_the_machine_is_run_by_ci_s_own_script_within_ci_s_limits() -> None:
    """The unit is in CI's slice, which the slots' script refuses to boot a machine outside; it
    waits for the sealed network and for CI's journal, where the console goes; and the program and
    the unit run the script where it is installed, with a slot it takes."""
    slots, network = _set_in("slot.sh"), _set_in("network.sh")
    assert _unit("Slice") == [slots["SLICE"]]
    needed = f"{network['NETWORK_UNIT']} systemd-journald@{slots['LOG_NAMESPACE']}.socket"
    assert _unit("Requires") == [needed]
    assert _unit("After") == [f"{needed} docker.service"]
    assert slots["LOG_NAMESPACE"] == CONSOLES
    assert Commands().slot == (slots["SLOT_INSTALLED"],)
    assert _unit("ExecStopPost") == [f"{slots['SLOT_INSTALLED']} clean ${{SLOT}}"]
    slot, = (value.removeprefix("SLOT=") for value in _unit("Environment"))
    assert 0 <= int(slot) < int(network["SLOT_COUNT"])


def test_the_command_takes_no_argument() -> None:
    """``shekel-build`` given anything refuses it before it asks systemd for anything, so no caller
    can think it chose what is built."""
    ran = subprocess.run([FORGE / "app-image" / "shekel-build.sh", "a-side-branch"], check=False,
                         capture_output=True, text=True)
    assert (ran.returncode, ran.stdout) == (2, "")
    assert "takes no argument" in ran.stderr
