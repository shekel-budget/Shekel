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
PACKAGES = FORGE.parent / "packages"
UNIT = (FORGE / "app-image" / "shekel-build.service").read_text(encoding="utf-8")


def _unit(key: str) -> list[str]:
    """Each value the unit gives ``key``, in order."""
    return re.findall(rf"^{key}=(.*)$", UNIT, re.MULTILINE)


def _set_in(script: str) -> dict[str, str]:
    """Each constant the script ``forge/ci-runner/SCRIPT`` sets, as it is written there."""
    text = (FORGE / "ci-runner" / script).read_text(encoding="utf-8")
    return dict(re.findall(r"^readonly ([A-Z_]+)=(\S+)$", text, re.MULTILINE))


def test_main_is_read_where_gitea_keeps_it_as_the_account_gitea_runs_as() -> None:
    """The folder on this host is where the live forge's compose file mounts the folder Gitea's
    settings keep repositories in, each at ``OWNER/NAME.git`` in lower case; and the account is the
    container's, whose group has the same number."""
    gitea, live = (yaml.safe_load((FORGE / "gitea" / name).read_text(encoding="utf-8"))[
        "services"]["gitea"] for name in ("docker-compose.yml", "docker-compose.live.yml"))
    settings = configparser.ConfigParser(interpolation=None)
    # Gitea's file begins with settings of no section, which Python's reader needs one for.
    settings.read_string("[DEFAULT]\n" + (FORGE / "gitea" / "config" / "app.ini").read_text(
        encoding="utf-8"))
    kept = PurePosixPath(settings["repository"]["ROOT"])
    mounts = {PurePosixPath(inside): PurePosixPath(here) for here, inside, *_ in (
        volume.split(":") for volume in live["volumes"])}
    below, = (inside for inside in mounts if kept.is_relative_to(inside))
    folder = mounts[below] / kept.relative_to(below)
    assert GITEA.url == f"{folder}/shekel-budget/shekel.git"
    assert gitea["user"] == f"{GITEA.account}:{GITEA.account}"


def test_the_account_main_is_read_as_may_reach_the_folder() -> None:
    """Each folder above it that the forge's package makes, by its tmpfiles entry, lets that
    account, or its group, whose number is the same, or every account, pass through: the git that
    reads ``main`` has no right of root's to pass one that does not (``forge/host/mirror.py``)."""
    entries = [line.split() for line in (
        PACKAGES / "homelab-forge" / "homelab-forge.tmpfiles").read_text(
            encoding="utf-8").splitlines() if line and not line.startswith("#")]
    above = {path: (int(mode, 8), user, group) for _, path, mode, user, group, _ in entries
             if PurePosixPath(GITEA.url).is_relative_to(path)}
    assert set(above) == {"/var/lib/homelab-forge", "/var/lib/homelab-forge/data"}
    account = str(GITEA.account)
    for path, (mode, user, group) in above.items():
        passes = 0o100 if user == account else 0o010 if group == account else 0o001
        assert mode & passes, path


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
