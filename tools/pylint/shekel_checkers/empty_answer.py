"""A named empty for an empty answer: ``shekel-bare-empty-comparison`` (W9912).

A test that says ``rows == []`` refuses a missing answer (``None``) and an empty answer of
another kind.  Pylint calls that comparison a fault wherever it can guess the type of ``rows``,
and suggests ``not rows``, which lets both pass.  So a test names the empty it expects, from
``tests/_empty.py``, and the bare literal is refused at every one, guessed or not: which ones
pylint guesses moves with code the test never touches (step#7324).

``tests/manual/`` is left out: its scripts are carried to older trees, which have no such module.
"""

from astroid import nodes

from pylint.checkers import BaseChecker

from ._common import _module_in_allowlist

_JUDGED_MODULES = frozenset({"tests"})
_LEFT_OUT_MODULES = frozenset({"tests.manual"})

_EQUALITIES = frozenset({"==", "!="})


def _named_empty(node: nodes.NodeNG) -> str | None:
    """Return the name ``tests/_empty.py`` gives the empty literal *node* is, else ``None``."""
    if isinstance(node, nodes.List) and not node.elts:
        return "EMPTY_LIST"
    if isinstance(node, nodes.Tuple) and not node.elts:
        return "EMPTY_TUPLE"
    if isinstance(node, nodes.Dict) and not node.items:
        return "EMPTY_DICT"
    return None


class ShekelEmptyAnswerChecker(BaseChecker):
    """Refuse an empty list, tuple or dict literal compared by ``==`` or ``!=`` in the tests."""

    name = "shekel-empty-answer"
    msgs = {
        "W9912": (
            "Compare with %s of tests/_empty.py, or say `not made` of a value the test made",
            "shekel-bare-empty-comparison",
            "An empty literal in a comparison is a pylint fault wherever pylint can guess the "
            "other side's type, and the `not rows` it suggests passes None and an empty value of "
            "another kind.  A named empty refuses both.  A list, tuple or dict the test made "
            "itself can be no other kind, so `not made` says as much of it.",
        ),
    }

    def visit_compare(self, node: nodes.Compare) -> None:
        """Flag each empty literal on either side of an ``==`` or ``!=`` of *node*.

        Args:
            node: The comparison, which may be a chain: ``a == b == []``.
        """
        if not _module_in_allowlist(node, _JUDGED_MODULES) or _module_in_allowlist(
                node, _LEFT_OUT_MODULES):
            return
        left = node.left
        for operator, right in node.ops:
            if operator in _EQUALITIES:
                for side in (left, right):
                    named = _named_empty(side)
                    if named is not None:
                        self.add_message("shekel-bare-empty-comparison", node=node, args=(named,))
            left = right
