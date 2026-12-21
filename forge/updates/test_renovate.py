"""Renovate's rules (``renovate.yaml``) against every version this repository pins.

Each pin is held by a digest, a commit or a sha256, so this looks for those: one that no rule
matches is one nobody would ever propose an update for, as the CI machines' downloads and the tools
in ``forge/ci-inputs/tools.txt`` were until plan#4379.
"""

import re
import subprocess
from pathlib import Path, PurePosixPath

import yaml

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = yaml.safe_load(Path(__file__).with_name("renovate.yaml").read_text(encoding="utf-8"))

# A digest or a sha256, or a commit.
FINGERPRINT = re.compile(r"(?<![0-9a-f])(?:[0-9a-f]{64}|[0-9a-f]{40})(?![0-9a-f])")
# Renovate's own readers, by the files they take and the lines they read there (release 45.44.5).
BUILT_IN = {
    "dockerfile": (re.compile(r"(^|/)Dockerfile[^/]*$"), re.compile(r"^FROM ")),
    "docker-compose": (re.compile(r"(^|/)(docker-)?compose[^/]*\.ya?ml$"),
                       re.compile(r"^ *image: ")),
}
# Where a fingerprint pins no version Renovate is to move, and why.
NOT_ITS = {
    "uv.lock": "Python's packages are the Monday refresh's",
    "pyproject.toml": "Python's build tools are the Monday refresh's",
    "docs/**": "prose",
    "plan/**": "the plan's records",
    "tests/**": "made-up fingerprints",
    "**/test_*.py": "made-up fingerprints",
    "tools/**/recorded/**": "recorded answers the tests read",
    "forge/gitea/secret-check/gitleaks.toml": "a comment saying where its rules came from",
    "forge/gitea/secret-check/known-findings": "this repository's own commits",
    "amortization-fix.patch": "this repository's own commits",
}
# The one pin no rule can watch: Firecracker's own kernel config, named by the commit of the
# release it belongs to, so it moves with Firecracker.
WITH_FIRECRACKER = "firecracker/eaf83bb718a559d324613d566eaf776b31a62340/resources/guest_configs/"


def _python(pattern: str) -> re.Pattern[str]:
    """One of Renovate's expressions as Python spells it: its named groups take a ``P``."""
    return re.compile(re.sub(r"\(\?<(?![=!])", "(?P<", pattern))


def _rules() -> dict[str, tuple[list[re.Pattern[str]], list[re.Pattern[str]]]]:
    """Each rule of ours, by its description: the files it takes and what it matches there."""
    return {rule["description"]: ([_python(files.strip("/"))
                                   for files in rule["managerFilePatterns"]],
                                  [_python(match) for match in rule["matchStrings"]])
            for rule in SETTINGS["customManagers"]}


def _pins() -> list[tuple[str, str]]:
    """Each line of a tracked file that holds a fingerprint, with its file; a line ending in a
    backslash is one with the next, as a Dockerfile reads it.
    """
    listed = subprocess.run(["git", "-C", ROOT, "grep", "-lIE", "[0-9a-f]{40}"], check=True,
                            capture_output=True, text=True, encoding="utf-8").stdout.splitlines()
    return [(path, line) for path in listed
            if not any(PurePosixPath(path).full_match(pattern) for pattern in NOT_ITS)
            for line in (ROOT / path).read_text("utf-8").replace("\\\n", "").splitlines()
            if FINGERPRINT.search(line)]


def _watchers(path: str, line: str) -> set[str]:
    """What proposes an update for the pin on ``line`` of ``path``."""
    built_in = {name for name, (files, reads) in BUILT_IN.items()
                if name in SETTINGS["enabledManagers"] and files.search(path)
                and reads.search(line)}
    return built_in | {name for name, (files, matches) in _rules().items()
                       if any(file.search(path) for file in files)
                       and any(match.search(line) for match in matches)}


def test_every_pin_has_one_watcher() -> None:
    """None goes unwatched, and none is moved twice."""
    watched = {(path, line): _watchers(path, line) for path, line in _pins()
               if WITH_FIRECRACKER not in line}
    assert {pin: found for pin, found in watched.items() if len(found) != 1} == {}


def test_every_watcher_has_a_pin() -> None:
    """A rule matching nothing watches something that moved away from it."""
    found = set().union(*(_watchers(path, line) for path, line in _pins()))
    assert found == {*BUILT_IN, *_rules()}


def test_a_fingerprint_left_out_is_still_there() -> None:
    """The exception goes when the pin it was made for does."""
    assert sum(WITH_FIRECRACKER in line for _, line in _pins()) == 1


def test_an_open_pull_request_follows_dev() -> None:
    """The judge leaves one that Gitea removed from the merge queue until it has a new commit
    (ruling plan#2468), and Renovate's run is what makes one: on ``dev`` as it is then, where one
    made again only on a conflict could wait for good."""
    assert SETTINGS["rebaseWhen"] == "behind-base-branch"


def test_a_closed_release_stays_closed() -> None:
    """Closing a pull request says "not this release" (ruling plan#2774): Renovate opens none again
    with the title of one that was closed."""
    assert SETTINGS["recreateWhen"] == "never"


def test_every_title_names_the_release_whole() -> None:
    """Closing a pull request skips what its title names (ruling plan#2774).  Set above the rules,
    this gives way to Renovate's own title for an image, which names of a major its number alone
    (measured 2026-12-20); set by a rule for every package, and by no other, it stands."""
    titled = [rule for rule in [SETTINGS, *SETTINGS["packageRules"]]
              if "commitMessageExtra" in rule]
    assert [rule.get("matchPackageNames") for rule in titled] == [["*"]]
    assert "newValue" in titled[0]["commitMessageExtra"]
    assert "newDigestShort" in titled[0]["commitMessageExtra"]
