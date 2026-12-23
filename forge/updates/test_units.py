"""The units in this folder against what reads them.

A release reads each of the Monday update's three steps from the journal, by the names
``tools/release/_updates.py``'s ``HOST`` holds, and that reading rests on how the units chain: the
timer starts the preparation, which starts the refresh once it has succeeded, which starts the
publish the same way, each ``Type=oneshot`` and none ``RemainAfterExit=``.  No unit requires
another service, so one that fails has run, and its alert (``tools/update/host_alert.py``), an
instance for that unit alone, names that run.  And the refresh's account reaches no token.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import pytest

from tools.release import HOST

HERE = Path(__file__).resolve().parent
PREPARE, REFRESH, PUBLISH = ("shekel-update-prepare.service", "shekel-update-refresh.service",
                             "shekel-update-publish.service")
SERVICES = (PREPARE, REFRESH, PUBLISH, "shekel-update-daily.service",
            "shekel-update-renovate.service")
#: What starts the alert for a unit that failed: an instance for that one unit.
ALERT = "shekel-update-alert@%n.service"


def unit(name: str) -> dict[str, dict[str, list[str]]]:
    """The unit file ``name`` in this folder: each section's keys, each with every value it is
    given, in order; a value of several words split into them, as systemd reads a list."""
    sections: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    section = ""
    for line in (HERE / name).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        if line.startswith("["):
            section = line.strip("[]")
            continue
        key, _, value = line.partition("=")
        sections[section][key].extend(value.split())
    return sections


def test_the_release_check_names_the_three_steps_and_their_timer() -> None:
    """HOST holds each step's unit in order, and the timer that starts the first, which is named
    for it, as the release tells whoever starts a run by hand."""
    assert [step.unit for step in HOST] == [PREPARE, REFRESH, PUBLISH]
    (timer,) = {step.timer for step in HOST}
    assert unit(timer)["Timer"]["Unit"] == [PREPARE]
    assert timer == PREPARE.replace(".service", ".timer")


def test_each_step_starts_the_next_and_no_other_unit_starts_one() -> None:
    """Once it has succeeded, so a step that fails is followed by none."""
    assert {name: unit(name)["Unit"]["OnSuccess"] for name in SERVICES} == {
        PREPARE: [REFRESH], REFRESH: [PUBLISH], PUBLISH: [],
        "shekel-update-daily.service": [], "shekel-update-renovate.service": []}


@pytest.mark.parametrize("name", SERVICES)
def test_no_unit_requires_another(name: str) -> None:
    """systemd starts the alert of a unit whose requirement failed, though it never ran, and hands
    it that unit's last run (measured 2026-12-20)."""
    needs = unit(name)["Unit"]
    assert not {"Requires", "Requisite", "BindsTo", "PartOf", "Upholds"} & set(needs)


@pytest.mark.parametrize("name", SERVICES)
def test_each_is_a_oneshot_that_does_not_stay_active(name: str) -> None:
    """Its start job ends when its command exits, so its result is the command's, and it has
    succeeded, which starts the next step, only once the command exited 0."""
    service = unit(name)["Service"]
    assert service["Type"] == ["oneshot"]
    assert "RemainAfterExit" not in service


@pytest.mark.parametrize("name", SERVICES)
def test_each_failure_starts_an_alert_for_that_unit(name: str) -> None:
    """systemd hands the MONITOR_ variables only to a handler started for one unit."""
    assert unit(name)["Unit"]["OnFailure"] == [ALERT]


def test_the_alert_needs_nothing_a_run_makes() -> None:
    """It runs from what install.sh put on the host.  From the clone, which holds no file until a
    publish has moved its checkout, it found no program (measured 2026-12-21; ruling#5159)."""
    alert = unit(ALERT.replace("%n.service", ".service"))
    assert alert["Service"]["WorkingDirectory"] == ["/usr/local/lib/shekel-update"]
    assert alert["Service"]["ExecStart"] == [
        "/usr/bin/python3", "-S", "-m", "tools.update.host_alert", "update"]
    assert not [word for section in alert.values() for words in section.values()
                for word in words if "/var/lib/shekel-update" in word]


def test_the_refresh_holds_no_credential() -> None:
    """None is handed to it, and it runs as an account of its own."""
    service = unit(REFRESH)["Service"]
    assert not [key for key in service if key.startswith(("LoadCredential", "SetCredential",
                                                          "ImportCredential", "EnvironmentFile"))]
    assert service["User"] == ["shekel-update-refresh"]


def test_the_refresh_sees_only_what_is_listed() -> None:
    """Its root is empty and nothing can write it, and each thing laid over it is one of these:
    none a token, a home, the clone or another service's file.  Its own folder alone can be
    written and kept.  A path added here is one more that package code can read and send out."""
    service = unit(REFRESH)["Service"]
    assert service["TemporaryFileSystem"] == ["/:ro", "/usr/local:ro", "/dev/shm"]
    assert service["BindReadOnlyPaths"] == [
        "/usr", "/bin", "/lib", "/lib64", "/etc/passwd", "/etc/group", "/etc/nsswitch.conf",
        "/etc/hosts", "/etc/resolv.conf", "/etc/ssl", "/etc/ca-certificates",
        "/usr/local/lib/shekel-update", "/var/lib/shekel-update/share"]
    assert service["BindPaths"] == ["/var/lib/shekel-update/refresh"]
    assert (service["PrivateTmp"], service["PrivateIPC"], service["PrivateDevices"]) == (
        ["yes"], ["yes"], ["yes"])
    # Unsaid, it is yes: MountAPIVFS= lays the journal's sockets over the root (2026-12-21).
    assert service["BindLogSockets"] == ["no"]
    assert not {"RootDirectory", "RootImage", "ReadWritePaths"} & set(service)


def test_the_refresh_has_limits() -> None:
    """Production runs on this host too, and package code nothing has judged could run away."""
    service = unit(REFRESH)["Service"]
    for limit in ("MemoryMax", "MemorySwapMax", "TasksMax", "CPUQuota", "TimeoutStartSec"):
        assert service[limit] not in ([], ["infinity"]), limit


def test_the_refresh_opens_no_local_socket() -> None:
    """The system bus and systemd answer any account on one, and the package code it runs is
    judged by nothing yet."""
    assert unit(REFRESH)["Service"]["RestrictAddressFamilies"] == ["AF_INET", "AF_INET6"]


def test_the_refresh_uses_the_network_card_alone() -> None:
    """The interfaces it may use are listed, so one nobody thought of is refused.  A list of the
    addresses to refuse left 13 of Docker's 17 networks out, Gitea's among them (2026-12-20)."""
    assert unit(REFRESH)["Service"]["RestrictNetworkInterfaces"] == ["enp19s0"]
