"""The forge's backup lists and checks every repository in a copy of Gitea's data folder
(``forge/gitea/programs/repositories.sh``, task#4445).

The nightly backup writes a copy's list with ``refs``, and the weekly restore test requires a
restored copy to print the same list and to pass ``fsck``, so a list that left a repository out,
or a check that read none, would pass a copy missing it. Each test builds bare repositories laid
out as Gitea lays them out (``git/repositories/OWNER/NAME.git``) and runs the script with this
host's git. What needs Docker or root (the stop and copy, the throwaway Gitea, the restore from the
off-site repository) is measured on throwaway forges (``forge/gitea/README.md``, "What was
rehearsed").
"""
from __future__ import annotations

import os
import pathlib
import stat
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "forge/gitea/programs/repositories.sh"
#: No git configuration but each test's own: no global or system file, no inherited GIT_ binding.
_ENVIRONMENT = {
    **{name: value for name, value in os.environ.items() if not name.startswith("GIT_")},
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}


def _git(repository: pathlib.Path, *args: str, stdin: str = "") -> str:
    """Runs git in the bare ``repository`` and returns what it printed, stripped."""
    done = subprocess.run(("git", "--git-dir", str(repository), *args), input=stdin,
                          capture_output=True, text=True, check=True, env=_ENVIRONMENT)
    return done.stdout.strip()


def _repository(data: pathlib.Path, name: str) -> pathlib.Path:
    """A new, empty bare repository at ``data/git/repositories/name``."""
    repository = data / "git/repositories" / name
    subprocess.run(("git", "init", "-q", "--bare", str(repository)), check=True, env=_ENVIRONMENT)
    return repository


def _commit(repository: pathlib.Path, text: str) -> str:
    """A commit in ``repository`` whose one file holds ``text``, made with git's plumbing: its
    id."""
    blob = _git(repository, "hash-object", "-w", "--stdin", stdin=text)
    tree = _git(repository, "mktree", stdin=f"100644 blob {blob}\tfile.txt\n")
    return _git(repository, "commit-tree", tree, "-m", text)


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    """``repositories.sh`` with ``args``, as the backup runs it, its exit status unchecked."""
    return subprocess.run(("bash", str(SCRIPT), *args), capture_output=True, text=True,
                          check=False, env=_ENVIRONMENT)


def _three(data: pathlib.Path) -> tuple[str, str, str, str]:
    """Gitea's layout holding three repositories: alice/one.git with two branches and an
    annotated tag, alice/two.git with nothing in it, and bob/three.git with one branch. The ids
    of one's two commits, of its tag and of three's commit."""
    one = _repository(data, "alice/one.git")
    first = _commit(one, "first")
    second = _commit(one, "second")
    _git(one, "update-ref", "refs/heads/main", first)
    _git(one, "update-ref", "refs/heads/topic", second)
    _git(one, "tag", "-a", "v1", "-m", "a tag", first)
    _repository(data, "alice/two.git")
    three = _repository(data, "bob/three.git")
    third = _commit(three, "third")
    _git(three, "update-ref", "refs/heads/main", third)
    tag = _git(one, "rev-parse", "refs/tags/v1")
    return first, second, tag, third


def test_refs_lists_every_repository_and_ref_sorted(tmp_path):
    """``refs`` prints each repository on a line of its own, an empty one included, and each ref
    as ``REPOSITORY OBJECT REF``, an annotated tag by the tag's own id, all in byte order, so a
    restored copy missing a repository or a ref prints a different list."""
    first, second, tag, third = _three(tmp_path)

    done = _run("refs", str(tmp_path))

    assert done.returncode == 0, done.stderr
    # Whole lines in byte order (LC_ALL=C sort), as Python sorts ASCII: a repository's own line
    # first, then its refs by object id.
    assert done.stdout.splitlines() == sorted([
        "alice/one.git",
        f"alice/one.git {first} refs/heads/main",
        f"alice/one.git {second} refs/heads/topic",
        f"alice/one.git {tag} refs/tags/v1",
        "alice/two.git",
        "bob/three.git",
        f"bob/three.git {third} refs/heads/main",
    ])


def test_fsck_passes_intact_repositories_and_fails_a_corrupt_object(tmp_path):
    """``fsck`` passes when every repository is whole, and fails, naming the repository, once one
    object in one of them is overwritten."""
    first, _second, _tag, _third = _three(tmp_path)
    assert _run("fsck", str(tmp_path)).returncode == 0

    obj = tmp_path / "git/repositories/alice/one.git/objects" / first[:2] / first[2:]
    obj.chmod(stat.S_IRUSR | stat.S_IWUSR)
    with obj.open("r+b") as handle:
        handle.seek(4)
        handle.write(b"xxxx")
    done = _run("fsck", str(tmp_path))

    assert done.returncode == 1
    assert "repositories.sh: git fsck failed in alice/one.git" in done.stderr


def test_a_copy_without_repositories_fails_both_ways(tmp_path):
    """A copy whose repositories folder is empty, or missing, fails ``refs`` and ``fsck``: each
    would otherwise pass having read nothing."""
    (tmp_path / "empty/git/repositories").mkdir(parents=True)

    for mode in ("refs", "fsck"):
        empty = _run(mode, str(tmp_path / "empty"))
        missing = _run(mode, str(tmp_path / "missing"))

        assert (empty.returncode, empty.stdout) == (1, "")
        assert "repositories.sh: no repository under" in empty.stderr
        assert (missing.returncode, missing.stdout) == (1, "")
        assert "repositories.sh: no " in missing.stderr


def test_an_unknown_mode_is_a_usage_error(tmp_path):
    """Anything but ``refs`` or ``fsck`` and one folder exits 2 with the usage."""
    _three(tmp_path)

    for args in (("list", str(tmp_path)), ("refs",), ("refs", str(tmp_path), "extra")):
        done = _run(*args)

        assert done.returncode == 2
        assert "usage: repositories.sh refs|fsck DATA" in done.stderr
