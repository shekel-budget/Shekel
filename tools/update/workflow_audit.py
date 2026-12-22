"""zizmor's online checks of Shekel's workflows, run on this computer each day, and what they find
told to the plan tracker (ruling#5134, ruling#5504).

**Why here.**  The required check, ``polyglot-lint``'s zizmor in ``.github/workflows/ci.yml``,
runs offline on both hosts, as the commit hook does: CI's machines on this computer reach no
internet (ruling#4457), and a GitHub outage never blocks a merge (ruling#5134).  zizmor's checks
that ask GitHub run here instead.  In zizmor 1.32.0 they are five, each about the action a
``uses:`` names: ``impostor-commit``, ``known-vulnerable-actions``, ``ref-confusion``,
``ref-version-mismatch`` and ``stale-action-refs``.

**What it runs** (:func:`audit`): the lock's zizmor in the checkout's venv, as the commit hook
runs it, online, over ``.github/`` at the commit the checkout holds, which the service's runner
moves to ``dev``'s tip first (``forge/scheduled-checks/``).  It reads GitHub with a token systemd
hands the unit, a fine-grained token of Josh's that reads public repositories alone
(ruling#5504).  Handed no token, zizmor warns that it runs offline, names the five it skips on
debug lines alone, and exits 0 (measured 2026-12-21), so a run that finds none fails rather than
pass having asked nothing.  A zizmor that stopped reading the token's variable would do the same,
so this command's tests hold the lock's zizmor to scheduling the five with the token handed it, on
every change to the lock (finding#5560).  zizmor is handed an environment holding the token alone,
and the folder systemd keeps the unit's cache in, so no variable of the run's turns it offline.  A
wrong token ends it with an error (``401 Unauthorized``, measured), as any failure of its own
does: ``--no-exit-codes`` leaves exit 0 to a run that audited, whatever it found.

**What it tells** (:func:`found`): every finding zizmor did not ignore.  The required check
passes the same files offline with the same pin, so what is left is what the online checks
found.  One ``found`` alert for each check that found anything, at the place :func:`place` names:
- its marks, each the ``uses:`` a finding is about, read from the file at the route zizmor gives
  (:func:`uses_at`), and for :data:`ADVISORIES` the advisory too, so each advisory is a thing
  told, as the image scan tells each CVE;
- its lines, where each was found and what zizmor says of it;
- its ``in_image``, the cards whose ship marker the audited commit holds, so a finding a shipped
  card's fix left in place is filed again (the tracker's ``server/alerts.py``).
The check whose most severe finding is the most severe is sent last, so the card it files is
first in the High group, as the image scan's order does.  A finding that names no ``uses:`` is a
failure, so a check of another kind is never dropped unsaid.

**Its failure** is told by the unit's ``OnFailure=`` (:mod:`tools.update.host_alert`), as a
failure of its runner is: it exits 1, its last line saying why.

It runs from the clone's venv, which holds the lock's packages (``yaml``, and quill's for its
door, :mod:`tools.quill.door`).

Usage, from the root of the clone at the commit to audit, with the installed ``quill`` on the
path and systemd's ``CREDENTIALS_DIRECTORY`` and ``CACHE_DIRECTORY`` set::

    .venv/bin/python -m tools.update.workflow_audit

It prints the commit audited, each finding's line and the plan's answer to each alert.  Exit
status: 0 the audit ran and the plan took each alert; 1 it could not audit, or the plan took
not every alert, saying which.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import yaml

from tools.ci.arcs import REPO
from tools.ci.gitcmd import GitError, git
from tools.quill import door
from tools.update import host_teller
from tools.update.teller import WORKFLOW_AUDIT, Untaken, capped

#: What is audited, under the checkout's root: the whole tree the required check reads.
AUDITED = ".github/"
#: The lock's zizmor in the checkout's venv, under its root, as the commit hook runs it
#: (``.pre-commit-config.yaml``).
ZIZMOR = ".venv/bin/zizmor"
#: The longest zizmor may take.  Its requests to GitHub have no limit of their own, so one that
#: hangs is stopped here.  A bound, not a measurement: 18 ``uses:`` of 8 actions on 2026-12-21.
ZIZMOR_SECONDS = 600
#: The variable naming the folder systemd hands the unit its credentials in, and the credential
#: there: the GitHub token, on a line of its own.
CREDENTIALS_VARIABLE = "CREDENTIALS_DIRECTORY"
CREDENTIAL = "github"
#: The variable naming the folder systemd keeps the unit's cache in: zizmor's, of GitHub's
#: answers.
CACHE_VARIABLE = "CACHE_DIRECTORY"
#: The check each of whose findings is one advisory: zizmor names it on the ``uses:``.
ADVISORIES = "known-vulnerable-actions"
#: zizmor's severities, the least first.
SEVERITIES = ("Informational", "Low", "Medium", "High")
#: How the title of a card filed for a check begins, the check following it.
TITLE = "Workflow audit: "

#: A telling: ``tell(teller, inputs)``, the plan's answer (:func:`host_teller.told`).
Tell = Callable[[str, Mapping[str, object]], str]


class NotAudited(RuntimeError):
    """zizmor could not be run, failed, or answered what this command cannot read; its message
    says which."""


@dataclass(frozen=True)
class Finding:
    """A finding of zizmor's: the ``check`` that found it, its zizmor ``severity``
    (:data:`SEVERITIES`' index), what it is about as its alert marks it (``mark``) and as a line
    says it (``line``), and what zizmor says of its check (``summary``, ``url``)."""

    check: str
    severity: int
    mark: str
    line: str
    summary: str
    url: str


def place(check: str) -> str:
    """Where what ``check`` found is told, as no other teller names a place."""
    return f"zizmor {check}"


def audit(root: Path, token: str, folder: str) -> str:
    """zizmor's JSON of its online audit of :data:`AUDITED` in the checkout at ``root``, by the
    zizmor there (:data:`ZIZMOR`), reading GitHub with ``token``, its cache in ``folder``, in an
    environment holding the token alone.  What it writes on standard error is written there
    here.

    Raises:
        NotAudited: when it could not be run, did not finish within :data:`ZIZMOR_SECONDS`, or
            exited anything but 0.
    """
    command = [str(root / ZIZMOR), "--format", "json", "--no-progress", "--no-exit-codes",
               "--cache-dir", folder, AUDITED]
    try:
        done = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False,
                              timeout=ZIZMOR_SECONDS,
                              env={"ZIZMOR_GITHUB_TOKEN": token})
    except subprocess.TimeoutExpired as error:
        raise NotAudited(f"zizmor did not finish within {ZIZMOR_SECONDS} s") from error
    except OSError as error:
        raise NotAudited(f"zizmor could not be run: {error}") from error
    if done.stderr:
        sys.stderr.write(done.stderr if done.stderr.endswith("\n") else done.stderr + "\n")
        sys.stderr.flush()
    if done.returncode:
        raise NotAudited(f"zizmor exited {done.returncode}, as it says above")
    return done.stdout


def uses_at(root: Path, path: str, route: Sequence[Mapping[str, object]]) -> str:
    """The ``uses:`` at ``route``, zizmor's way to a key of the YAML file ``path`` under
    ``root`` (``{"Key": name}`` or ``{"Index": n}`` each step), which ends at a ``uses`` key.

    Raises:
        NotAudited: when the route ends at no ``uses`` key, or leads to nothing that is one.
    """
    if not route or route[-1] != {"Key": "uses"}:
        raise NotAudited(f"zizmor named {path} at {list(route)}, which is no uses:")
    node: object = yaml.safe_load((root / path).read_text(encoding="utf-8"))
    try:
        for step in route:
            node = node[step["Key"] if "Key" in step else step["Index"]]
    except (KeyError, IndexError, TypeError) as error:
        raise NotAudited(f"{path} holds nothing at zizmor's {list(route)}") from error
    if not isinstance(node, str):
        raise NotAudited(f"{path} holds {node!r:.80} at zizmor's {list(route)}, not a uses:")
    return node


def findings(said: str, root: Path) -> list[Finding]:
    """Each finding zizmor did not ignore in ``said``, its JSON (format v1) of an audit of the
    checkout at ``root``: what each is about read at its one primary location (:func:`uses_at`).

    Raises:
        NotAudited: when ``said`` is not that JSON, or a finding names no ``uses:``.
    """
    try:
        answer = json.loads(said)
        items = [item for item in answer if not item["ignored"]]
    except (ValueError, TypeError, KeyError) as error:
        raise NotAudited(f"zizmor answered what is not its list of findings: {said!r:.200}") \
            from error
    return [_finding(item, root) for item in items]


def _finding(item: Mapping[str, object], root: Path) -> Finding:
    """The finding ``item``, one of zizmor's JSON, of the checkout at ``root``.

    Raises:
        NotAudited: when it is not as zizmor's JSON v1 has it, or names no ``uses:``.
    """
    try:
        check = str(item["ident"])
        primary = [where for where in item["locations"]
                   if where["symbolic"]["kind"] == "Primary"]
        if len(primary) != 1:
            raise NotAudited(f"zizmor's {check} named {len(primary)} primary places, not one")
        symbolic, concrete = primary[0]["symbolic"], primary[0]["concrete"]
        path = str(symbolic["key"]["Local"]["verbatim_path"])
        noted = str(symbolic["annotation"])
        row = int(concrete["location"]["start_point"]["row"]) + 1
        severity = SEVERITIES.index(item["determinations"]["severity"])
        uses = uses_at(root, path, symbolic["route"]["route"])
        return Finding(check, severity, f"{uses} {noted}" if check == ADVISORIES else uses,
                       f"{path}:{row}: {uses}: {noted}", str(item["desc"]), str(item["url"]))
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise NotAudited(f"zizmor answered a finding this command cannot read: {item!r:.200}") \
            from error


def found(done: Sequence[Finding], revision: str, when: str,
          in_image: Sequence[int]) -> list[dict[str, object]]:
    """One ``found`` alert for each check ``done`` holds a finding of (the module says what each
    holds), found at ``when`` in the commit ``revision``, ``in_image`` the cards whose ship marker
    it holds: each mark and line once, in ``done``'s order, and the check with the most severe
    finding last."""
    checks: dict[str, list[Finding]] = {}
    for finding in done:
        checks.setdefault(finding.check, []).append(finding)
    alerts = []
    for check, items in sorted(checks.items(),
                               key=lambda pair: (max(item.severity for item in pair[1]), pair[0])):
        told = list(dict.fromkeys((item.mark, item.line) for item in items))
        alerts.append({
            "kind": "found", "place": place(check),
            "marks": [mark for mark, _ in told], "lines": [line for _, line in told],
            "title": capped(TITLE, check),
            "body": f"The daily workflow audit on this computer found these at {when} by "
                    f"zizmor's online check `{check}`, in `{AUDITED}` at `dev`'s commit "
                    f"`{revision}`: {items[0].summary} ({items[0].url}).",
            "in_image": list(in_image)})
    return alerts


def _handed(environment: Mapping[str, str], name: str) -> str:
    """The value ``environment`` sets ``name`` to.

    Raises:
        ValueError: when it is unset or empty.
    """
    if not (value := environment.get(name, "")):
        raise ValueError(f"{name} is not set")
    return value


def _token(environment: Mapping[str, str]) -> str:
    """The GitHub token in the credential systemd hands the unit (:data:`CREDENTIAL`).

    Raises:
        OSError: when it cannot be read.
        ValueError: when its folder is not named, or it holds no token.
    """
    path = Path(_handed(environment, CREDENTIALS_VARIABLE)) / CREDENTIAL
    if not (token := path.read_text(encoding="utf-8").strip()):
        raise ValueError(f"{path} holds no token")
    return token


def main(argv: Sequence[str] | None = None, root: Path = REPO,
         environment: Mapping[str, str] = os.environ, tell: Tell = host_teller.told,
         clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> int:
    """Audit the checkout at ``root`` with zizmor online, print what it found, and tell the plan
    by ``tell`` of each check that found anything, at the time ``clock`` reads at the start; exit
    as the module says."""
    argparse.ArgumentParser(prog="python -m tools.update.workflow_audit",
                            description="zizmor's online checks of the workflows, told to the "
                                        "plan tracker (ruling#5134).").parse_args(argv)
    when = door.instant(clock())
    try:
        token = _token(environment)
        revision = git(root, "rev-parse", "--verify", "HEAD^{commit}").strip()
        done = findings(audit(root, token, _handed(environment, CACHE_VARIABLE)), root)
        in_image = sorted(door.markers_in(root, revision)[0]) if done else []
    except (NotAudited, GitError, OSError, ValueError) as error:
        print(f"workflow audit: nothing was told: {error}", file=sys.stderr, flush=True)
        return 1
    print("\n".join([f"workflow audit: {AUDITED} at {revision}: {len(done)} found",
                     *(f"  {finding.check}: {finding.line}" for finding in done)]), flush=True)
    untold = []
    for alert in found(done, revision, when, in_image):
        try:
            answer = tell(WORKFLOW_AUDIT, alert)
        except Untaken as error:
            print(f"workflow audit: {alert['place']}: nothing was told: {error}",
                  file=sys.stderr, flush=True)
            untold.append(str(alert["place"]))
            continue
        print(f"workflow audit: {alert['place']}: {answer}", flush=True)
    if untold:
        print(f"workflow audit: failed: the plan took nothing for {', '.join(untold)}",
              file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
