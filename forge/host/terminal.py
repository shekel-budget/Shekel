"""Text homelab-apply prints that it did not write, made safe for Josh's terminal.

A build's log, git's messages and a package's files are written by whoever made the commit, which
Josh has not yet approved.  A character a terminal acts on, rather than prints, could hide or
rewrite a line he is shown, or leave the terminal drawing what follows invisibly, so each is
printed as its escape: ``\\x1b``, ``\\n``, ``\\u202e``.
"""

import unicodedata

# Control, format, surrogate and unassigned characters, and line and paragraph separators.
_ACTED_ON = frozenset({"Cc", "Cf", "Cs", "Cn", "Zl", "Zp"})


def visible(text: str) -> str:
    """``text``, as one line, with each character a terminal acts on, but a tab, escaped."""
    return "".join(character.encode("unicode_escape").decode("ascii")
                   if character != "\t" and unicodedata.category(character) in _ACTED_ON
                   else character for character in text)


def visible_lines(text: str) -> str:
    """``text``, its lines kept, with each other character a terminal acts on escaped."""
    return "\n".join(visible(line) for line in text.split("\n"))
