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
packages = ["homelab-apply", "forge"]

[shekel.branches.main]
rule = "reachable from branch"
packages = ["shekel-prod"]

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
               (Branch("dev", REACHABLE, ("homelab-apply", "forge")),
                Branch("main", REACHABLE, ("shekel-prod",)))),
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
    (BOTH.replace("packages = []", 'packages = "backup"'),
     "its packages are a list of packages' names, not 'backup'"),
    (BOTH.replace("packages = []", "packages = [1]"),
     r"its packages are a list of packages' names, not \[1\]"),
    (BOTH.replace("packages = []", 'packages = ["../backup"]'),
     "its packages are a list of packages' names"),
    (BOTH.replace("packages = []", 'packages = ["-backup"]'),
     "its packages are a list of packages' names"),
    (BOTH.replace("packages = []", 'packages = ["back up"]'),
     "its packages are a list of packages' names"),
    (BOTH.replace("packages = []", 'packages = [""]'),
     "its packages are a list of packages' names"),
])
def test_a_malformed_file_is_refused(
        write_sources: Callable[[str], Path], text: str, refused: str) -> None:
    """A file that is not TOML, names nothing, or holds a malformed source or branch is
    refused."""
    with pytest.raises(Refusal, match=refused):
        read_sources(write_sources(text))


@pytest.mark.parametrize(("packages", "refused"), [
    ('["forge"]', "under shekel's dev and homelab's main"),
    ('["shekel-prod"]', "under shekel's main and homelab's main"),
    ('["backup", "backup"]', "under homelab's main and homelab's main"),
])
def test_a_package_named_twice_is_refused(
        write_sources: Callable[[str], Path], packages: str, refused: str) -> None:
    """A package installs from one branch, so no two branches, nor one twice, name it."""
    with pytest.raises(Refusal, match=f"names the package .* twice, {refused}: a package "
                                      f"installs from one branch"):
        read_sources(write_sources(BOTH.replace("packages = []", f"packages = {packages}")))
