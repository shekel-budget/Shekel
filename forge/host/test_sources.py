"""The sources file: what it names, and each way it is refused."""

from collections.abc import Callable
from pathlib import Path

import pytest

from refusal import Refusal
from sources import DESCENDS, REACHABLE, Branch, Source, read_sources

BOTH = """
[shekel]
url = "https://example.invalid/shekel.git"

[shekel.branches.dev]
rule = "reachable from branch"
packages = ["homelab-apply", "homelab-forge"]

[shekel.branches.main]
rule = "reachable from branch"
packages = ["homelab-shekel"]

[homelab]
url = "ssh://git@example.invalid/homelab.git"

[homelab.branches.main]
rule = "descends from installed"
packages = []
"""


def test_each_source_and_branch_is_read_in_the_order_the_file_names_it(
        write_sources: Callable[[str], Path]) -> None:
    """Each table is a source, with its address and each branch's rule and packages."""
    assert read_sources(write_sources(BOTH)) == [
        Source("shekel", "https://example.invalid/shekel.git",
               (Branch("dev", REACHABLE, ("homelab-apply", "homelab-forge")),
                Branch("main", REACHABLE, ("homelab-shekel",)))),
        Source("homelab", "ssh://git@example.invalid/homelab.git",
               (Branch("main", DESCENDS, ()),))]


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    """With no sources file there is nothing to install from."""
    with pytest.raises(Refusal, match="cannot be read"):
        read_sources(tmp_path / "sources")


_HOMELAB_MAIN = 'rule = "descends from installed"\npackages = []\n'


@pytest.mark.parametrize(("text", "refused"), [
    ("[shekel\n", "is not TOML"),
    ("", "names no source"),
    (BOTH.replace("[homelab]", "[Homelab]").replace("[homelab.", "[Homelab."),
     "a name is lower-case letters"),
    (BOTH.replace('[homelab]', '["../homelab"]').replace('[homelab.', '["../homelab".'),
     "a name is lower-case letters"),
    ('shekel = "dev"\n', "is not a table"),
    (BOTH.replace('url = "ssh://git@example.invalid/homelab.git"\n', ""),
     r"source 'homelab': holds \['branches'\], not exactly \['branches', 'url'\]"),
    (BOTH.replace('url = "ssh://git@example.invalid/homelab.git"\n',
                  'url = "ssh://git@example.invalid/homelab.git"\nbranch = "main"\n'),
     "source 'homelab': holds .*, not exactly"),
    (BOTH.replace('url = "ssh://git@example.invalid/homelab.git"', "url = 1"),
     "its url is a string that is not empty"),
    (BOTH.replace('url = "ssh://git@example.invalid/homelab.git"', 'url = ""'),
     "its url is a string that is not empty"),
    (BOTH.replace(f"\n[homelab.branches.main]\n{_HOMELAB_MAIN}", "branches = {}\n"),
     "its branches are a table holding at least one branch"),
    (BOTH.replace(f"\n[homelab.branches.main]\n{_HOMELAB_MAIN}", 'branches = "main"\n'),
     "its branches are a table holding at least one branch"),
    (BOTH.replace("[homelab.branches.main]", '[homelab.branches."main:dev"]'),
     "branch 'main:dev': is not a branch's name"),
    (BOTH.replace("[homelab.branches.main]", '[homelab.branches."+main"]'),
     "branch '\\+main': is not a branch's name"),
    (BOTH.replace("[homelab.branches.main]", '[homelab.branches."a/../b"]'),
     "branch 'a/../b': is not a branch's name"),
    (BOTH.replace(f"[homelab.branches.main]\n{_HOMELAB_MAIN}", "[homelab.branches]\nmain = 1\n"),
     "branch 'main': is not a table"),
    (BOTH.replace(_HOMELAB_MAIN, 'rule = "descends from installed"\n'),
     r"branch 'main': holds \['rule'\], not exactly \['packages', 'rule'\]"),
    (BOTH.replace(_HOMELAB_MAIN, f'{_HOMELAB_MAIN}branch = "main"\n'),
     "branch 'main': holds .*, not exactly"),
    (BOTH.replace('rule = "descends from installed"', 'rule = "any"'),
     "its rule is 'reachable from branch' or 'descends from installed', not 'any'"),
    (BOTH.replace("packages = []", 'packages = "homelab-backup"'),
     "its packages are a list of names, each homelab-NAME, .*: not 'homelab-backup'"),
    (BOTH.replace("packages = []", "packages = [1]"),
     r"its packages are a list of names, each homelab-NAME, .*: not \[1\]"),
    (BOTH.replace("packages = []", 'packages = ["homelab-../backup"]'),
     "its packages are a list of names, each homelab-NAME, "),
    (BOTH.replace("packages = []", 'packages = ["homelab--backup"]'),
     "its packages are a list of names, each homelab-NAME, "),
    (BOTH.replace("packages = []", 'packages = ["homelab-back up"]'),
     "its packages are a list of names, each homelab-NAME, "),
    (BOTH.replace("packages = []", 'packages = [""]'),
     "its packages are a list of names, each homelab-NAME, "),
])
def test_a_malformed_file_is_refused(
        write_sources: Callable[[str], Path], text: str, refused: str) -> None:
    """A file that is not TOML, names nothing, or holds a malformed source or branch is
    refused."""
    with pytest.raises(Refusal, match=refused):
        read_sources(write_sources(text))


@pytest.mark.parametrize("name", ["forge", "restic", "homelab", "homelab-", "Homelab-x",
                                  "shekel-forge", "my-homelab-x"])
def test_a_package_not_named_as_the_homelabs_is_refused(
        write_sources: Callable[[str], Path], name: str) -> None:
    """A name that does not begin ``homelab-``, or ends there, could be a repository's."""
    with pytest.raises(Refusal, match=(
            rf"source 'homelab', branch 'main': its packages are a list of names, each "
            rf"homelab-NAME, which no repository's package has, so that pacman never takes one "
            rf"for another: not \['{name}'\]$")):
        read_sources(write_sources(BOTH.replace("packages = []", f'packages = ["{name}"]')))


@pytest.mark.parametrize(("packages", "refused"), [
    ('["homelab-forge"]', "under shekel's dev and homelab's main"),
    ('["homelab-shekel"]', "under shekel's main and homelab's main"),
    ('["homelab-backup", "homelab-backup"]', "under homelab's main and homelab's main"),
])
def test_a_package_named_twice_is_refused(
        write_sources: Callable[[str], Path], packages: str, refused: str) -> None:
    """A package installs from one branch, so no two branches, nor one twice, name it."""
    with pytest.raises(Refusal, match=f"names the package .* twice, {refused}: a package "
                                      f"installs from one branch"):
        read_sources(write_sources(BOTH.replace("packages = []", f"packages = {packages}")))


# A source that is a folder on this host, and whose it is.
FOLDER = """
[shekel]
url = "/srv/git/shekel.git"
account = 1100

[shekel.branches.main]
rule = "reachable from branch"
packages = ["homelab-shekel"]
"""


def test_a_folder_is_read_with_its_account(write_sources: Callable[[str], Path]) -> None:
    """A source may say whose folder it is, by number."""
    assert read_sources(write_sources(FOLDER)) == [
        Source("shekel", "/srv/git/shekel.git",
               (Branch("main", REACHABLE, ("homelab-shekel",)),), 1100)]


@pytest.mark.parametrize(("was", "now", "refused"), [
    ("account = 1100", "account = 0", "is the number of one other than root, not 0$"),
    ("account = 1100", "account = -1", "is the number of one other than root, not -1$"),
    ("account = 1100", "account = true", "is the number of one other than root, not True$"),
    ("account = 1100", 'account = "git"', "is the number of one other than root, not 'git'$"),
    ('"/srv/git/shekel.git"', '"http://127.0.0.1:3000/shekel.git"',
     "its url is that account's folder, an absolute path, not 'http://127.0.0.1:3000/"),
    ('"/srv/git/shekel.git"', '"srv/git/shekel.git"',
     "its url is that account's folder, an absolute path, not 'srv/git/shekel.git'"),
    ("reachable from branch", "descends from installed",
     "by which root would write into its folder: main$"),
])
def test_an_account_that_does_not_fit_its_source_is_refused(
        write_sources: Callable[[str], Path], was: str, now: str, refused: str) -> None:
    """An account is a number other than root's, of a folder root never writes into: one beside
    an address would be read by nobody's account, without a word."""
    assert was in FOLDER
    with pytest.raises(Refusal, match=refused):
        read_sources(write_sources(FOLDER.replace(was, now)))
