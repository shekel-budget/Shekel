"""The sources file: what it names, and each way it is refused."""

from collections.abc import Callable
from pathlib import Path

import pytest

from refusal import Refusal
from sources import DESCENDS, REACHABLE, Source, read_sources

BOTH = """
[shekel]
url = "https://example.invalid/shekel.git"
branch = "dev"
rule = "reachable from branch"

[homelab]
url = "ssh://git@example.invalid/homelab.git"
branch = "main"
rule = "descends from installed"
"""


def test_each_source_is_read_in_the_order_the_file_names_it(
        write_sources: Callable[[str], Path]) -> None:
    """Each table is a source, with its address, branch and rule."""
    assert read_sources(write_sources(BOTH)) == [
        Source("shekel", "https://example.invalid/shekel.git", "dev", REACHABLE),
        Source("homelab", "ssh://git@example.invalid/homelab.git", "main", DESCENDS)]


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    """With no sources file there is nothing to install from."""
    with pytest.raises(Refusal, match="cannot be read"):
        read_sources(tmp_path / "sources")


@pytest.mark.parametrize(("text", "refused"), [
    ("[shekel\n", "is not TOML"),
    ("", "names no source"),
    (BOTH.replace("[homelab]", "[Homelab]"), "a name is lower-case letters"),
    (BOTH.replace("[homelab]", "[../homelab]"), "is not TOML"),
    (BOTH.replace('[homelab]', '["../homelab"]'), "a name is lower-case letters"),
    ('shekel = "dev"\n', "is not a table"),
    (BOTH.replace('branch = "main"\n', ""), r"holds \['rule', 'url'\], not exactly"),
    (BOTH.replace('branch = "main"\n', 'branch = "main"\nkey = "k"\n'), "not exactly"),
    (BOTH.replace('url = "ssh://git@example.invalid/homelab.git"', "url = 1"),
     "is a string that is not empty"),
    (BOTH.replace('url = "ssh://git@example.invalid/homelab.git"', 'url = ""'),
     "is a string that is not empty"),
    (BOTH.replace('branch = "main"', 'branch = "main:dev"'), "is not a branch's name"),
    (BOTH.replace('branch = "main"', 'branch = "+main"'), "is not a branch's name"),
    (BOTH.replace('branch = "main"', 'branch = "a/../b"'), "is not a branch's name"),
    (BOTH.replace('rule = "descends from installed"', 'rule = "any"'),
     "its rule is 'reachable from branch' or 'descends from installed', not 'any'"),
])
def test_a_malformed_file_is_refused(
        write_sources: Callable[[str], Path], text: str, refused: str) -> None:
    """A file that is not TOML, names nothing, or holds a malformed source is refused."""
    with pytest.raises(Refusal, match=refused):
        read_sources(write_sources(text))
